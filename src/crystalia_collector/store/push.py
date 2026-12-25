"""Push a finished survey file to a central store."""

from __future__ import annotations

import io
import os
import queue
import re
import tempfile
import time
from collections.abc import Callable, Iterator
from collections.abc import Set as AbstractSet
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO, cast

import pyoxigraph
import structlog

from crystalia_collector.store.config import StoreProfile
from crystalia_collector.store.errors import PushError, StoreError
from crystalia_collector.store.http import QUIET_KINDS, StoreClient

SUPPORTED_MAJOR = 4
CHUNK = 64 * 1024
COUNT_QUERY = "SELECT (COUNT(*) AS ?n) WHERE { ?s ?p ?o }"
CRYS = "https://w3id.org/crystalia/"
PROV = "http://www.w3.org/ns/prov#"
RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
CONFORMS_TO = "http://purl.org/dc/terms/conformsTo"
CATALOG = f"{CRYS}Catalog"
SURVEY = f"{CRYS}Survey"
ENDED_AT = f"{PROV}endedAtTime"
GENERATED_BY = f"{PROV}wasGeneratedBy"
ITEM = f"{CRYS}Item"
VERSION = re.compile(r"/schema/(\d+)\.")
BATCH_TRIPLES = 10_000
MAX_IN_FLIGHT = 5
DELETE_TRIPLES = 1_000
POLL_SECONDS = 0.1
ITEM_TAIL = f"<{ITEM}> .\n".encode()
TYPE_MARK = f" <{RDF_TYPE}> ".encode()

type Progress = Callable[[str, int, int], None]
type Cancel = Callable[[], bool]

HINTS = {
    "config": "Fix the store profile.",
    "auth": "Check the user and password in the store profile.",
    "unreachable": "Start the store or fix the profile url.",
    "timeout": "Raise upload_timeout in the profile, then push again.",
    "http": "Check the store logs, then push again.",
    "rejected": "The store refused the request; read the engine reply.",
    "refused": "The store refused the request; read the engine reply.",
}


@dataclass(frozen=True)
class PushResult:
    """Figures of one finished push; `triples_sent` counts the bulk body only."""

    triples_sent: int
    store_count_before: int
    store_count_after: int
    duration_ms: float


@dataclass(frozen=True)
class PushCancelled:
    """A push stopped on request; the sent survey-owned triples are deleted."""

    path: str
    triples_sent: int
    triples_deleted: int


class _CancelledError(Exception):
    """Raised by `_Reader.read` when the cancel flag is set; `push` catches it."""


class _Reader(io.BufferedIOBase):
    """Binary file reader that polls `cancel` and reports bytes read."""

    def __init__(self, file: BinaryIO, total: int, phase: str, progress: Progress | None, cancel: Cancel | None):
        super().__init__()
        self._file = file
        self._total = total
        self._phase = phase
        self._progress = progress
        self._cancel = cancel
        self._done = 0

    def read(self, size: int | None = -1) -> bytes:
        if self._cancel is not None and self._cancel():
            raise _CancelledError
        data = self._file.read(-1 if size is None else size)
        self._done += len(data)
        if self._progress is not None:
            self._progress(self._phase, self._done, self._total)
        return data

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._file.tell()

    def seek(self, offset: int, whence: int = os.SEEK_SET, /) -> int:
        position = self._file.seek(offset, whence)
        self._done = position
        return position

    def __iter__(self) -> Iterator[bytes]:
        self.seek(0)
        while chunk := self.read(CHUNK):
            yield chunk


@dataclass(frozen=True)
class _Batch:
    start: int
    end: int
    triples: int


class _Slice:
    """One batch of the body file; every iteration restarts at its first byte."""

    def __init__(self, path: Path, batch: _Batch) -> None:
        self._path = path
        self._batch = batch

    def __iter__(self) -> Iterator[bytes]:
        left = self._batch.end - self._batch.start
        with self._path.open("rb") as handle:
            handle.seek(self._batch.start)
            while left > 0:
                data = handle.read(min(CHUNK, left))
                if not data:
                    return
                left -= len(data)
                yield data


@dataclass
class _Facts:
    """What the check pass keeps from the file."""

    types: dict[str, set[str]] = field(default_factory=dict)
    conforms: dict[str, list[str]] = field(default_factory=dict)
    generated: dict[str, str] = field(default_factory=dict)
    ends: dict[str, list[pyoxigraph.Triple]] = field(default_factory=dict)
    blanks: set[str] = field(default_factory=set)

    def take(self, quad: pyoxigraph.Quad) -> None:
        subject, predicate, obj = quad.subject, quad.predicate, quad.object
        for term in (subject, obj):
            if isinstance(term, pyoxigraph.BlankNode):
                self.blanks.add(term.value)
        name = predicate.value
        if not isinstance(subject, pyoxigraph.NamedNode):
            return
        if name == RDF_TYPE and isinstance(obj, pyoxigraph.NamedNode):
            if obj.value not in (CATALOG, SURVEY):
                return
            self.types.setdefault(obj.value, set()).add(subject.value)
        elif name == CONFORMS_TO:
            self.conforms.setdefault(subject.value, []).append(str(getattr(obj, "value", obj)))
        elif name == GENERATED_BY and isinstance(obj, pyoxigraph.NamedNode):
            self.generated[subject.value] = obj.value
        elif name == ENDED_AT:
            self.ends.setdefault(subject.value, []).append(pyoxigraph.Triple(subject, predicate, obj))


@dataclass(frozen=True)
class _Checked:
    survey: pyoxigraph.NamedNode
    end_time: pyoxigraph.Triple
    owned: frozenset[bytes]


def _format(path: Path) -> pyoxigraph.RdfFormat:
    if path.suffix == ".nt":
        return pyoxigraph.RdfFormat.N_TRIPLES
    return pyoxigraph.RdfFormat.TURTLE


def _version_problem(values: list[str | None]) -> str:
    older = f"data model older than {SUPPORTED_MAJOR}.0.0; reharvest the source with the current collector"
    if not values:
        return older
    for value in values:
        found = VERSION.search(value) if value else None
        if found is None or int(found.group(1)) < SUPPORTED_MAJOR:
            return older
        if int(found.group(1)) > SUPPORTED_MAJOR:
            return f"data model newer than {SUPPORTED_MAJOR}.x; update the collector"
    return ""


def _judge(facts: _Facts) -> _Checked | str:
    catalogs = sorted(facts.types.get(CATALOG, ()))
    versions: list[str | None] = [next(iter(facts.conforms.get(c, [])), None) for c in catalogs]
    problem = _version_problem(versions)
    if problem:
        return problem
    if facts.blanks:
        count = len(facts.blanks)
        return f"{count} blank node{'s' if count != 1 else ''}; reharvest with the current collector"
    surveys = facts.types.get(SURVEY, set())
    if not surveys:
        return "no Survey in the file; reharvest the source"
    lead = facts.generated.get(catalogs[0], "")
    survey = lead if lead in surveys else min(surveys)
    ends = facts.ends.get(survey, [])
    if not ends:
        return "the survey has no prov:endedAtTime; let the harvest finish, then push again"
    if len(ends) > 1:
        return "the survey has more than one prov:endedAtTime; reharvest the source"
    if not isinstance(ends[0].object, pyoxigraph.Literal):
        return "prov:endedAtTime of the survey must be a literal"
    owned = frozenset(f"<{iri}>".encode() for iri in (survey, *catalogs))
    return _Checked(pyoxigraph.NamedNode(survey), ends[0], owned)


def _check(path: Path, size: int, progress: Progress | None, cancel: Cancel | None) -> _Checked | str:
    facts = _Facts()
    try:
        with path.open("rb") as handle:
            reader = _Reader(handle, size, "checking", progress, cancel)
            for quad in pyoxigraph.parse(cast(BinaryIO, reader), format=_format(path)):
                facts.take(quad)
    except OSError as exc:
        return f"cannot read the file ({exc.strerror or exc})"
    except SyntaxError as exc:
        return f"the file is not valid RDF ({exc}); reharvest the source"
    return _judge(facts)


def _write_body(
    path: Path, size: int, out: BinaryIO, held: pyoxigraph.Triple, progress: Progress | None, cancel: Cancel | None
) -> list[_Batch]:
    batches: list[_Batch] = []
    start = position = count = 0
    with path.open("rb") as handle:
        reader = _Reader(handle, size, "writing", progress, cancel)
        for quad in pyoxigraph.parse(cast(BinaryIO, reader), format=_format(path)):
            if quad.subject == held.subject and quad.predicate == held.predicate:
                continue
            line = f"{quad.subject} {quad.predicate} {quad.object} .\n".encode()
            out.write(line)
            position += len(line)
            count += 1
            if count == BATCH_TRIPLES:
                batches.append(_Batch(start, position, count))
                start, count = position, 0
    if count:
        batches.append(_Batch(start, position, count))
    return batches


@contextmanager
def _scratch() -> Iterator[tuple[BinaryIO, Path]]:
    handle, name = tempfile.mkstemp(suffix=".nt")
    location = Path(name)
    try:
        with os.fdopen(handle, "wb") as out:
            yield out, location
    finally:
        location.unlink(missing_ok=True)


def _count(client: StoreClient) -> int | StoreError:
    rows = client.select(COUNT_QUERY, "count")
    if isinstance(rows, StoreError):
        return rows
    try:
        return int(rows[0]["n"])
    except (IndexError, KeyError, ValueError):
        endpoint = client.profile.url
        return StoreError("http", "count", endpoint, None, f"{client.profile.name}: unreadable count reply", "")


def _failure(error: StoreError, path: Path) -> PushError:
    hint = HINTS.get(error.kind, "")
    message = f"{error.message}. {hint} The file stays at {path}."
    return PushError(error.kind, str(path), message, error)


def _refused(path: Path, problem: str) -> PushError:
    return PushError("refused", str(path), f"{path}: {problem}")


@dataclass
class _Sent:
    """What the batch loop did: batches launched, triples confirmed, first error, cancel seen."""

    launched: int = 0
    confirmed: int = 0
    error: StoreError | None = None
    cancelled: bool = False


def _note(progress: Progress | None, phase: str, done: int, total: int) -> None:
    if progress is not None:
        progress(phase, done, total)


def _post(clients: queue.Queue[StoreClient], path: Path, batch: _Batch) -> StoreError | None:
    client = clients.get()
    try:
        return client.gsp_post(_Slice(path, batch), content_type="application/n-triples")
    finally:
        clients.put(client)


def _send_batches(
    path: Path, batches: list[_Batch], client: StoreClient, progress: Progress | None, cancel: Cancel | None
) -> _Sent:
    sent = _Sent()
    total = sum(batch.triples for batch in batches)
    clients: queue.Queue[StoreClient] = queue.Queue()
    clients.put(client)
    extras: list[StoreClient] = []
    running: dict[Future[StoreError | None], _Batch] = {}
    try:
        for _ in range(min(MAX_IN_FLIGHT, len(batches)) - 1):
            extras.append(client.sibling())
            clients.put(extras[-1])
        with ThreadPoolExecutor(max_workers=MAX_IN_FLIGHT) as pool:
            _note(progress, "sending", 0, total)
            while sent.launched < len(batches) or running:
                while sent.launched < len(batches) and len(running) < MAX_IN_FLIGHT and _may_launch(sent, cancel):
                    batch = batches[sent.launched]
                    running[pool.submit(_post, clients, path, batch)] = batch
                    sent.launched += 1
                if not running:
                    break
                finished, _ = wait(running, timeout=POLL_SECONDS, return_when=FIRST_COMPLETED)
                for future in finished:
                    batch = running.pop(future)
                    outcome = future.result()
                    if outcome is not None:
                        sent.error = sent.error or outcome
                        continue
                    sent.confirmed += batch.triples
                    _note(progress, "sending", sent.confirmed, total)
    finally:
        for extra in extras:
            extra.close()
    if sent.error is None and not sent.cancelled and cancel is not None and cancel():
        sent.cancelled = True
    return sent


def _may_launch(sent: _Sent, cancel: Cancel | None) -> bool:
    if sent.error is not None or sent.cancelled:
        return False
    if cancel is not None and cancel():
        sent.cancelled = True
        return False
    return True


def _is_owned(subject: bytes, subjects: AbstractSet[bytes]) -> bool:
    return subject in subjects


def _delete_text(lines: list[bytes]) -> str:
    return "DELETE DATA {\n" + b"".join(lines).decode() + "}"


def _item_subjects(body_path: Path) -> set[bytes]:
    items: set[bytes] = set()
    with body_path.open("rb") as handle:
        for line in handle:
            if line.endswith(ITEM_TAIL) and TYPE_MARK in line:
                items.add(line.split(b" ", 1)[0])
    return items


def _owned_lines(body_path: Path, end: int, subjects: AbstractSet[bytes]) -> Iterator[bytes]:
    position = 0
    with body_path.open("rb") as handle:
        for line in handle:
            position += len(line)
            if position > end:
                return
            if _is_owned(line.split(b" ", 1)[0], subjects):
                yield line


def _cleanup(
    client: StoreClient, body_path: Path, end: int, owned: frozenset[bytes], progress: Progress | None
) -> int | StoreError:
    subjects = owned | _item_subjects(body_path)
    total = 0
    for _ in _owned_lines(body_path, end, subjects):
        total += 1
    deleted = 0
    chunk: list[bytes] = []
    _note(progress, "deleting", 0, total)
    for line in _owned_lines(body_path, end, subjects):
        chunk.append(line)
        if len(chunk) == DELETE_TRIPLES:
            failed = client.update(_delete_text(chunk), "cleanup")
            if failed is not None:
                return failed
            deleted += len(chunk)
            chunk = []
            _note(progress, "deleting", deleted, total)
    if chunk:
        failed = client.update(_delete_text(chunk), "cleanup")
        if failed is not None:
            return failed
        deleted += len(chunk)
        _note(progress, "deleting", deleted, total)
    return deleted


def _cancelled(
    client: StoreClient,
    path: Path,
    body_path: Path,
    batches: list[_Batch],
    sent: _Sent,
    owned: frozenset[bytes],
    progress: Progress | None,
) -> PushCancelled | PushError:
    launched = batches[: sent.launched]
    end = launched[-1].end if launched else 0
    deleted = _cleanup(client, body_path, end, owned, progress) if launched else 0
    if isinstance(deleted, StoreError):
        return _failure(deleted, path)
    return PushCancelled(str(path), sum(batch.triples for batch in launched), deleted)


def _transfer(
    path: Path, client: StoreClient, progress: Progress | None, cancel: Cancel | None, started: float
) -> PushResult | PushError | PushCancelled:
    size = path.stat().st_size if path.exists() else 0
    checked = _check(path, size, progress, cancel)
    if isinstance(checked, str):
        return _refused(path, checked)
    before = _count(client)
    if isinstance(before, StoreError):
        return _failure(before, path)
    with _scratch() as (out, body_path):
        batches = _write_body(path, size, out, checked.end_time, progress, cancel)
        out.close()
        ping = client.ask("health")
        if isinstance(ping, StoreError):
            return _failure(ping, path)
        sent = _send_batches(body_path, batches, client, progress, cancel)
        if sent.error is not None:
            return _failure(sent.error, path)
        if sent.cancelled:
            return _cancelled(client, path, body_path, batches, sent, checked.owned, progress)
    end = checked.end_time
    ended = client.update(f"INSERT DATA {{ {end.subject} {end.predicate} {end.object} }}", "end-time")
    if isinstance(ended, StoreError):
        return _failure(ended, path)
    after = _count(client)
    if isinstance(after, StoreError):
        return _failure(after, path)
    return PushResult(sent.confirmed, before, after, round((time.perf_counter() - started) * 1000, 1))


def push(
    path: Path,
    profile: StoreProfile,
    progress: Progress | None = None,
    *,
    client: StoreClient | None = None,
    cancel: Cancel | None = None,
) -> PushResult | PushError | PushCancelled:
    """Check, then upload `path` to the store; the end time goes last."""
    started = time.perf_counter()
    path = Path(path)
    owned = client is None
    active = StoreClient(profile) if client is None else client
    try:
        outcome = _transfer(path, active, progress, cancel, started)
    except _CancelledError:
        outcome = PushCancelled(str(path), 0, 0)
    finally:
        if owned:
            active.close()
    _record(profile, outcome, started)
    return outcome


def _record(profile: StoreProfile, outcome: PushResult | PushError | PushCancelled, started: float) -> None:
    log = structlog.get_logger()
    duration = round((time.perf_counter() - started) * 1000, 1)
    if isinstance(outcome, PushResult):
        log.info(
            "store.push",
            triples_sent=outcome.triples_sent,
            store_count_before=outcome.store_count_before,
            store_count_after=outcome.store_count_after,
            duration_ms=duration,
        )
        return
    if isinstance(outcome, PushCancelled):
        log.warning(
            "store.push",
            **{"store.profile": profile.name, "error.kind": "cancelled"},
            triples_sent=outcome.triples_sent,
            triples_deleted=outcome.triples_deleted,
            duration_ms=duration,
        )
        return
    quiet = outcome.kind in QUIET_KINDS or outcome.kind == "refused"
    emit = log.warning if quiet else log.error
    emit("store.push", **{"store.profile": profile.name, "error.kind": outcome.kind}, duration_ms=duration)
