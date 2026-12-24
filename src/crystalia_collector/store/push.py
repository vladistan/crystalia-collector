"""Push a finished survey file to a central store."""

from __future__ import annotations

import io
import os
import re
import tempfile
import time
from collections.abc import Callable, Iterator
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
VERSION = re.compile(r"/schema/(\d+)\.")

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


class _CancelledError(Exception):
    """The caller asked to stop."""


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


class _Replay:
    """Body that restarts at byte 0 on every send; httpx never rewinds."""

    def __init__(self, reader: _Reader) -> None:
        self._reader = reader

    def __iter__(self) -> Iterator[bytes]:
        return iter(self._reader)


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
        return f"survey {survey} has no prov:endedAtTime; let the harvest finish, then push again"
    if len(ends) > 1:
        return f"survey {survey} has more than one prov:endedAtTime; reharvest the source"
    if not isinstance(ends[0].object, pyoxigraph.Literal):
        return f"prov:endedAtTime of survey {survey} must be a literal"
    return _Checked(pyoxigraph.NamedNode(survey), ends[0])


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
) -> int:
    sent = 0
    with path.open("rb") as handle:
        reader = _Reader(handle, size, "writing", progress, cancel)
        for quad in pyoxigraph.parse(cast(BinaryIO, reader), format=_format(path)):
            if quad.subject == held.subject and quad.predicate == held.predicate:
                continue
            out.write(f"{quad.subject} {quad.predicate} {quad.object} .\n".encode())
            sent += 1
    return sent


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


def _transfer(
    path: Path, client: StoreClient, progress: Progress | None, cancel: Cancel | None, started: float
) -> PushResult | PushError:
    size = path.stat().st_size if path.exists() else 0
    checked = _check(path, size, progress, cancel)
    if isinstance(checked, str):
        return _refused(path, checked)
    before = _count(client)
    if isinstance(before, StoreError):
        return _failure(before, path)
    with _scratch() as (out, body_path):
        sent = _write_body(path, size, out, checked.end_time, progress, cancel)
        out.close()
        ping = client.ask("health")
        if isinstance(ping, StoreError):
            return _failure(ping, path)
        with body_path.open("rb") as body:
            reader = _Reader(body, body_path.stat().st_size, "sending", progress, cancel)
            posted = client.gsp_post(_Replay(reader), content_type="application/n-triples")
    if isinstance(posted, StoreError):
        return _failure(posted, path)
    end = checked.end_time
    ended = client.update(f"INSERT DATA {{ {end.subject} {end.predicate} {end.object} }}", "end-time")
    if isinstance(ended, StoreError):
        return _failure(ended, path)
    after = _count(client)
    if isinstance(after, StoreError):
        return _failure(after, path)
    return PushResult(sent, before, after, round((time.perf_counter() - started) * 1000, 1))


def push(
    path: Path,
    profile: StoreProfile,
    progress: Progress | None = None,
    *,
    client: StoreClient | None = None,
    cancel: Cancel | None = None,
) -> PushResult | PushError:
    """Check, then upload `path` to the store; the end time goes last."""
    started = time.perf_counter()
    path = Path(path)
    owned = client is None
    active = StoreClient(profile) if client is None else client
    try:
        outcome = _transfer(path, active, progress, cancel, started)
    except _CancelledError:
        outcome = PushError("cancelled", str(path), f"Push of {path} stopped; no end time was sent.")
    finally:
        if owned:
            active.close()
    _record(profile, outcome, started)
    return outcome


def _record(profile: StoreProfile, outcome: PushResult | PushError, started: float) -> None:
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
    quiet = outcome.kind in QUIET_KINDS or outcome.kind in ("refused", "cancelled")
    emit = log.warning if quiet else log.error
    emit("store.push", **{"store.profile": profile.name, "error.kind": outcome.kind}, duration_ms=duration)
