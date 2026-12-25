"""Synchronous HTTP client for one store profile."""

from __future__ import annotations

import dataclasses
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from types import TracebackType
from typing import Any, Self
from urllib.parse import quote

import httpx
import pyoxigraph
import sentry_sdk
import structlog

from crystalia_collector.store.config import StoreProfile, safe_url
from crystalia_collector.store.errors import StoreError

REPLY_LIMIT = 2048
QUIET_KINDS = frozenset({"unreachable", "timeout", "auth"})


class _BadReplyError(Exception):
    """The store answered 2xx with a body the client cannot read."""


def gsp_target(url: str, graph: str | None) -> str:
    """Graph Store Protocol (GSP) URL for the default or a named graph; keeps a query already in `url`."""
    glue = "&" if "?" in url else "?"
    if graph:
        return f"{url}{glue}graph={quote(graph, safe='')}"
    return f"{url}{glue}default"


def _auth(profile: StoreProfile, password: str) -> httpx.Auth | None:
    if profile.auth_type == "basic":
        return httpx.BasicAuth(profile.username, password)
    if profile.auth_type == "digest":
        return httpx.DigestAuth(profile.username, password)
    return None


def _ssm_client(aws_profile: str, aws_region: str) -> Any:
    import boto3

    session = boto3.Session(profile_name=aws_profile or None)
    return session.client("ssm", region_name=aws_region or None)


def _parse_select(response: httpx.Response) -> list[dict[str, str]]:
    try:
        bindings = response.json()["results"]["bindings"]
        return [{name: term["value"] for name, term in row.items()} for row in bindings]
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise _BadReplyError(f"unreadable SELECT result: {type(exc).__name__}") from exc


def _parse_ask(response: httpx.Response) -> bool:
    try:
        answer = response.json()["boolean"]
    except (ValueError, KeyError, TypeError) as exc:
        raise _BadReplyError(f"unreadable ASK result: {type(exc).__name__}") from exc
    if not isinstance(answer, bool):
        raise _BadReplyError("ASK result is not a boolean")
    return answer


def _parse_construct(response: httpx.Response) -> list[pyoxigraph.Triple]:
    try:
        quads = pyoxigraph.parse(response.content, format=pyoxigraph.RdfFormat.N_TRIPLES)
        return [pyoxigraph.Triple(q.subject, q.predicate, q.object) for q in quads]
    except SyntaxError as exc:
        raise _BadReplyError(f"unreadable N-Triples: {exc}") from exc


def _no_body(_response: httpx.Response) -> None:
    return None


class StoreClient:
    """One reusable connection pool for a profile; every call returns a value or a StoreError."""

    def __init__(
        self, profile: StoreProfile, transport: httpx.BaseTransport | None = None, ssm_client: Any = None
    ) -> None:
        self.profile = profile
        self._ssm_client = ssm_client
        self._lock = threading.Lock()
        self._failure: StoreError | None = None
        self._secret: str | None = None
        self._transport = transport
        self._pending = bool(profile.password_ssm_parameter) and not profile.password
        self._client = httpx.Client(
            auth=None if self._pending else _auth(profile, profile.password),
            timeout=profile.timeout,
            transport=transport,
        )

    def __repr__(self) -> str:
        return f"StoreClient({self.profile.describe()!r})"

    def _resolve(self, query_kind: str, endpoint: str) -> StoreError | None:
        """Fetch the AWS parameter store password once; later calls reuse the outcome."""
        if not self._pending and self._failure is None:
            return None
        with self._lock:
            if self._pending:
                self._failure = self._fetch_password(query_kind, endpoint)
                self._pending = False
            failure = self._failure
        if failure is None:
            return None
        return StoreError("config", query_kind, endpoint, None, failure.message, "")

    def _fetch_password(self, query_kind: str, endpoint: str) -> StoreError | None:
        profile = self.profile
        try:
            client = self._ssm_client or _ssm_client(profile.aws_profile, profile.aws_region)
            reply = client.get_parameter(Name=profile.password_ssm_parameter, WithDecryption=True)
            password = str(reply["Parameter"]["Value"])
        except Exception as exc:  # any AWS failure becomes a config error
            message = (
                f"{profile.name}: cannot read password from SSM parameter {profile.password_ssm_parameter} "
                f"(AWS profile {profile.aws_profile or 'default'}, region {profile.aws_region or 'default'}): "
                f"{type(exc).__name__}"
            )
            return StoreError("config", query_kind, endpoint, None, message, "")
        self._secret = password
        auth = _auth(profile, password)
        if auth is not None:
            self._client.auth = auth
        return None

    def sibling(self) -> StoreClient:
        """A client for the same profile with its own pool and auth state; safe to use in another thread."""
        profile = self.profile
        if self._secret is not None:
            profile = dataclasses.replace(profile, password=self._secret, password_ssm_parameter="")
        return StoreClient(profile, self._transport, self._ssm_client)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def select(self, text: str, query_kind: str) -> list[dict[str, str]] | StoreError:
        """Run SELECT; each row maps variable name to the bound term's value."""
        return self._query(text, query_kind, "application/sparql-results+json", _parse_select)

    def ask(self, query_kind: str) -> bool | StoreError:
        """Run `ASK {}`; True means the store answered."""
        return self._query("ASK {}", query_kind, "application/sparql-results+json", _parse_ask)

    def construct(self, text: str, query_kind: str) -> Iterator[pyoxigraph.Triple] | StoreError:
        """Run CONSTRUCT; the triples are parsed before the call returns."""
        result = self._query(text, query_kind, "application/n-triples", _parse_construct)
        return result if isinstance(result, StoreError) else iter(result)

    def update(self, text: str, query_kind: str) -> None | StoreError:
        """Send a SPARQL update to the update URL."""
        timeout = httpx.Timeout(self.profile.timeout)
        url = self.profile.update_url
        return self._run(
            query_kind,
            url,
            lambda: self._client.post(
                url, content=text.encode(), headers={"content-type": "application/sparql-update"}, timeout=timeout
            ),
            _no_body,
        )

    def gsp_post(
        self,
        body: Iterable[bytes],
        graph: str | None = None,
        content_type: str = "text/turtle",
        query_kind: str = "upload",
    ) -> None | StoreError:
        """POST a streamed body to the graph store; `upload_timeout` bounds read and write."""
        timeout = httpx.Timeout(self.profile.upload_timeout)
        url = self.profile.gsp_url
        target = gsp_target(url, graph)
        return self._run(
            query_kind,
            url,
            lambda: self._client.post(target, content=body, headers={"content-type": content_type}, timeout=timeout),
            _no_body,
        )

    def _query[T](
        self, text: str, query_kind: str, accept: str, parse: Callable[[httpx.Response], T]
    ) -> T | StoreError:
        timeout = httpx.Timeout(self.profile.timeout)
        url = self.profile.url
        headers = {"content-type": "application/sparql-query", "accept": accept}
        return self._run(
            query_kind,
            url,
            lambda: self._client.post(url, content=text.encode(), headers=headers, timeout=timeout),
            parse,
        )

    def _run[T](
        self,
        query_kind: str,
        url: str,
        send: Callable[[], httpx.Response],
        parse: Callable[[httpx.Response], T],
    ) -> T | StoreError:
        endpoint = safe_url(url)
        started = time.perf_counter()
        unresolved = self._resolve(query_kind, endpoint)
        if unresolved is not None:
            self._record(query_kind, endpoint, None, None, started, unresolved)
            return unresolved
        with sentry_sdk.start_span(op="http.client", name="store.request") as span:
            span.set_data("query.kind", query_kind)
            span.set_data("store.profile", self.profile.name)
            span.set_data("store.endpoint", endpoint)
            outcome, status = self._attempt(query_kind, endpoint, send, parse)
            if isinstance(outcome, StoreError):
                span.set_status("internal_error")
                span.set_data("error.kind", outcome.kind)
        rows = len(outcome) if isinstance(outcome, list) else None
        self._record(query_kind, endpoint, status, rows, started, outcome if isinstance(outcome, StoreError) else None)
        return outcome

    def _attempt[T](
        self,
        query_kind: str,
        endpoint: str,
        send: Callable[[], httpx.Response],
        parse: Callable[[httpx.Response], T],
    ) -> tuple[T | StoreError, int | None]:
        def fail(kind: str, status: int | None, message: str, reply: str = "") -> tuple[StoreError, int | None]:
            return StoreError(kind, query_kind, endpoint, status, message, reply), status

        profile = self.profile
        try:
            response = send()
        except httpx.TimeoutException as exc:
            return fail("timeout", None, f"{profile.name}: request timed out ({type(exc).__name__})")
        except httpx.TransportError as exc:
            return fail("unreachable", None, f"{profile.name}: cannot reach {endpoint} ({exc})")
        status = response.status_code
        reply = response.content[:REPLY_LIMIT].decode("utf-8", errors="ignore")
        if status in (401, 403):
            who = profile.username or "anonymous"
            return fail("auth", status, f"{profile.name}: store refused user {who} ({status})", reply)
        if not 200 <= status < 300:
            kind = "rejected" if 400 <= status < 500 else "http"
            return fail(kind, status, f"{profile.name}: store answered {status}", reply)
        try:
            return parse(response), status
        except _BadReplyError as exc:
            return fail("http", status, f"{profile.name}: {exc}", reply)

    def _record(
        self,
        query_kind: str,
        endpoint: str,
        status: int | None,
        rows: int | None,
        started: float,
        error: StoreError | None,
    ) -> None:
        fields: dict[str, Any] = {
            "query.kind": query_kind,
            "store.backend": self.profile.endpoint_type,
            "store.profile": self.profile.name,
            "store.endpoint": endpoint,
            "rows": rows,
            "status": status,
            "duration_ms": round((time.perf_counter() - started) * 1000, 1),
        }
        log = structlog.get_logger()
        if error is None:
            log.info("store.request", **fields)
            return
        fields["error.kind"] = error.kind
        if error.kind in QUIET_KINDS:
            log.warning("store.request", **fields)
            return
        log.error("store.request", **fields)
        with sentry_sdk.new_scope() as scope:
            for key in ("query.kind", "store.profile", "store.endpoint", "error.kind"):
                scope.set_tag(key, fields[key])
            sentry_sdk.capture_message(error.message, level="error")
