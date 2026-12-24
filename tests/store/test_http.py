import socket
import threading
import time

import httpx
import pytest
import sentry_sdk
from structlog.testing import capture_logs

from crystalia_collector.store.config import StoreProfile
from crystalia_collector.store.errors import StoreError
from crystalia_collector.store.http import StoreClient

PASSWORD = "s3cret-pw"


def make_profile(**over):
    values = {
        "name": "lab",
        "url": "http://store:7878/query",
        "update_url": "http://store:7878/update",
        "gsp_url": "http://store:7878/store",
        "endpoint_type": "oxigraph",
        "timeout": 30.0,
        "upload_timeout": 1800.0,
        "auth_type": "none",
        "username": "",
        "password": "",
        "database": "",
    }
    values.update(over)
    return StoreProfile(**values)


def make_client(handler, **over):
    return StoreClient(make_profile(**over), transport=httpx.MockTransport(handler))


def reply(status=200, text="", **kw):
    return lambda request: httpx.Response(status, text=text, **kw)


def raises(exc):
    def handler(request):
        raise exc

    return handler


SELECT_JSON = (
    '{"head":{"vars":["s","n"]},"results":{"bindings":['
    '{"s":{"type":"uri","value":"http://a"},"n":{"type":"literal","value":"3"}},'
    '{"s":{"type":"uri","value":"http://b"}}]}}'
)


@pytest.fixture(autouse=True)
def sentry_capture(monkeypatch):
    monkeypatch.setenv("SENTRY_DSN", "")
    events, transactions = [], []

    def keep(store):
        def hook(event, _hint):
            store.append(event)

        return hook

    sentry_sdk.init(
        dsn="http://key@127.0.0.1:9/1",
        traces_sample_rate=1.0,
        before_send=keep(events),
        before_send_transaction=keep(transactions),
        shutdown_timeout=0,
    )
    yield events, transactions
    client = sentry_sdk.get_client()
    if client.is_active():
        client.close()
    for scope in (sentry_sdk.get_global_scope(), sentry_sdk.get_isolation_scope(), sentry_sdk.get_current_scope()):
        scope.set_client(None)


def test_select_returns_value_rows_and_posts_the_query():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, text=SELECT_JSON, headers={"content-type": "application/sparql-results+json"})

    rows = make_client(handler).select("SELECT * WHERE {?s ?p ?o}", "list")
    assert rows == [{"s": "http://a", "n": "3"}, {"s": "http://b"}]
    request = seen[0]
    assert request.method == "POST"
    assert str(request.url) == "http://store:7878/query"
    assert request.headers["content-type"] == "application/sparql-query"
    assert request.headers["accept"] == "application/sparql-results+json"
    assert request.content == b"SELECT * WHERE {?s ?p ?o}"


@pytest.mark.parametrize(
    ("call", "body"),
    [
        (lambda c: c.select("SELECT 1", "list"), "[1]"),
        (lambda c: c.select("SELECT 1", "list"), "not json"),
        (lambda c: c.ask("health"), '{"boolean": "yes"}'),
        (lambda c: c.ask("health"), "{}"),
        (lambda c: c.construct("CONSTRUCT {} WHERE {}", "slice"), "junk"),
    ],
    ids=["select-shape", "select-json", "ask-type", "ask-missing", "construct-syntax"],
)
def test_unreadable_2xx_body_is_http_error(call, body):
    err = call(make_client(reply(200, body)))
    assert isinstance(err, StoreError)
    assert err.kind == "http"
    assert err.status == 200


@pytest.mark.parametrize(("body", "expected"), [('{"boolean": true}', True), ('{"boolean": false}', False)])
def test_ask(body, expected):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, text=body)

    assert make_client(handler).ask("health") is expected
    assert seen[0].content == b"ASK {}"


def test_construct_returns_triples():
    nt = '<http://a> <http://b> "c" .\n<http://a> <http://b> <http://d> .\n'
    triples = list(make_client(reply(200, nt)).construct("CONSTRUCT {?s ?p ?o} WHERE {?s ?p ?o}", "slice"))
    assert len(triples) == 2
    assert str(triples[0].subject.value) == "http://a"


def test_update_posts_to_update_url():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(204)

    assert make_client(handler).update("INSERT DATA {}", "mark") is None
    assert str(seen[0].url) == "http://store:7878/update"
    assert seen[0].headers["content-type"] == "application/sparql-update"
    assert seen[0].content == b"INSERT DATA {}"


def test_gsp_post_streams_body_to_gsp_url():
    seen = []

    def handler(request):
        seen.append((request, request.read()))
        return httpx.Response(204)

    chunks = iter([b"<a> <b> ", b"<c> .\n"])
    assert make_client(handler).gsp_post(chunks, graph="http://g/1") is None
    request, body = seen[0]
    assert body == b"<a> <b> <c> .\n"
    assert request.url.path == "/store"
    assert request.url.params["graph"] == "http://g/1"
    assert request.headers["content-type"] == "text/turtle"


def test_gsp_post_without_graph_targets_default_graph():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(204)

    make_client(handler).gsp_post([b"x"])
    assert "default" in seen[0].url.params


def timeouts_of(request):
    return request.extensions["timeout"]


@pytest.mark.parametrize(
    ("over", "query_timeout", "upload_timeout"),
    [({}, 30.0, 1800.0), ({"timeout": 4.0, "upload_timeout": 99.0}, 4.0, 99.0)],
    ids=["defaults", "per-profile"],
)
def test_timeout_per_call_kind(over, query_timeout, upload_timeout):
    seen = {}

    def handler(request):
        seen[request.url.path] = timeouts_of(request)
        return httpx.Response(200, text='{"boolean": true}') if request.url.path == "/query" else httpx.Response(204)

    client = make_client(handler, **over)
    client.ask("health")
    client.update("DELETE WHERE {?s ?p ?o}", "mark")
    client.gsp_post([b"x"])
    assert seen["/query"]["read"] == query_timeout
    assert seen["/update"]["read"] == query_timeout
    assert seen["/store"]["read"] == upload_timeout
    assert seen["/store"]["write"] == upload_timeout


def test_basic_auth_sends_credentials():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, text='{"boolean": true}')

    client = make_client(handler, auth_type="basic", username="bob", password=PASSWORD)
    assert client.ask("health") is True
    assert seen[0].headers["authorization"].startswith("Basic ")


def test_no_auth_sends_no_authorization_header():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, text='{"boolean": true}')

    make_client(handler).ask("health")
    assert "authorization" not in seen[0].headers


CHALLENGE = {"www-authenticate": 'Digest realm="r", nonce="abc", qop="auth", algorithm=MD5'}


def test_digest_answers_the_challenge():
    seen = []

    def handler(request):
        seen.append(request)
        if "authorization" not in request.headers:
            return httpx.Response(401, headers=CHALLENGE)
        return httpx.Response(200, text='{"boolean": true}')

    client = make_client(handler, auth_type="digest", username="bob", password=PASSWORD)
    assert client.ask("health") is True
    assert len(seen) == 2
    assert seen[1].headers["authorization"].startswith("Digest ")


def test_digest_401_after_the_challenge_is_auth_error():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(401, headers=CHALLENGE)

    err = make_client(handler, auth_type="digest", username="bob", password=PASSWORD).ask("health")
    assert isinstance(err, StoreError)
    assert err.kind == "auth"
    assert err.status == 401
    assert "lab" in err.message
    assert "bob" in err.message
    assert PASSWORD not in err.message
    assert len(seen) == 2


@pytest.mark.parametrize("status", [401, 403])
def test_401_and_403_are_auth(status):
    err = make_client(reply(status, "denied")).ask("health")
    assert isinstance(err, StoreError)
    assert err.kind == "auth"
    assert err.status == status
    assert err.query_kind == "health"
    assert err.endpoint == "http://store:7878/query"


@pytest.mark.parametrize("status", [500, 502, 503])
def test_5xx_is_http(status):
    err = make_client(reply(status, "engine down")).select("SELECT 1", "list")
    assert isinstance(err, StoreError)
    assert err.kind == "http"
    assert err.status == status
    assert err.engine_reply == "engine down"


@pytest.mark.parametrize("status", [400, 404, 422])
def test_other_4xx_is_rejected_with_engine_reply(status):
    err = make_client(reply(status, "parse error at line 1")).select("SELECT 1", "list")
    assert isinstance(err, StoreError)
    assert err.kind == "rejected"
    assert err.status == status
    assert err.engine_reply == "parse error at line 1"


def test_redirect_is_http_error():
    err = make_client(reply(302, "", headers={"location": "http://elsewhere/"})).ask("health")
    assert isinstance(err, StoreError)
    assert err.kind == "http"


def test_engine_reply_is_cut_to_2kb():
    err = make_client(reply(400, "x" * 5000)).select("SELECT 1", "list")
    assert len(err.engine_reply.encode()) == 2048


def test_engine_reply_cut_keeps_valid_text():
    err = make_client(reply(400, "é" * 3000)).select("SELECT 1", "list")
    assert len(err.engine_reply.encode()) <= 2048
    assert err.engine_reply.startswith("é")


@pytest.mark.parametrize(
    ("exc", "kind"),
    [
        (httpx.ConnectError("refused"), "unreachable"),
        (httpx.ReadError("reset"), "unreachable"),
        (httpx.ReadTimeout("slow"), "timeout"),
        (httpx.ConnectTimeout("slow"), "timeout"),
        (httpx.WriteTimeout("slow"), "timeout"),
    ],
    ids=["connect", "read-error", "read-timeout", "connect-timeout", "write-timeout"],
)
def test_transport_failures_map_to_kinds(exc, kind):
    err = make_client(raises(exc)).ask("health")
    assert isinstance(err, StoreError)
    assert err.kind == kind
    assert err.status is None
    assert err.endpoint == "http://store:7878/query"


def test_stalled_server_ends_within_limit_plus_one_second():
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    held = []
    threading.Thread(target=lambda: held.append(server.accept()), daemon=True).start()
    port = server.getsockname()[1]
    client = StoreClient(make_profile(url=f"http://127.0.0.1:{port}/query", timeout=0.4))
    started = time.monotonic()
    err = client.ask("health")
    elapsed = time.monotonic() - started
    server.close()
    assert isinstance(err, StoreError)
    assert err.kind == "timeout"
    assert elapsed < 1.4


def test_refused_connection_is_unreachable():
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    err = StoreClient(make_profile(url=f"http://127.0.0.1:{port}/query")).ask("health")
    assert isinstance(err, StoreError)
    assert err.kind == "unreachable"


def test_success_writes_one_info_line():
    with capture_logs() as logs:
        make_client(reply(200, SELECT_JSON)).select("SELECT 1", "list")
    assert len(logs) == 1
    line = logs[0]
    assert line["event"] == "store.request"
    assert line["log_level"] == "info"
    assert line["query.kind"] == "list"
    assert line["store.backend"] == "oxigraph"
    assert line["store.profile"] == "lab"
    assert line["store.endpoint"] == "http://store:7878/query"
    assert line["rows"] == 2
    assert line["status"] == 200
    assert line["duration_ms"] >= 0
    assert "error.kind" not in line


QUIET = [
    (raises(httpx.ConnectError("x")), "unreachable"),
    (raises(httpx.ReadTimeout("x")), "timeout"),
    (reply(401), "auth"),
]
LOUD = [(reply(500), "http"), (reply(400, "bad"), "rejected")]


@pytest.mark.parametrize(("handler", "kind"), QUIET, ids=[k for _, k in QUIET])
def test_quiet_failure_logs_warning_and_sends_no_event(handler, kind, sentry_capture):
    events, _ = sentry_capture
    with capture_logs() as logs:
        make_client(handler).select("SELECT 1", "list")
    assert len(logs) == 1
    assert logs[0]["log_level"] == "warning"
    assert logs[0]["error.kind"] == kind
    assert logs[0]["query.kind"] == "list"
    assert events == []


@pytest.mark.parametrize(("handler", "kind"), LOUD, ids=[k for _, k in LOUD])
def test_loud_failure_logs_error_and_sends_one_event(handler, kind, sentry_capture):
    events, _ = sentry_capture
    with capture_logs() as logs:
        make_client(handler).select("SELECT 1", "list")
    assert len(logs) == 1
    assert logs[0]["log_level"] == "error"
    assert logs[0]["error.kind"] == kind
    assert len(events) == 1
    tags = events[0]["tags"]
    assert tags["error.kind"] == kind
    assert tags["query.kind"] == "list"
    assert tags["store.profile"] == "lab"
    assert tags["store.endpoint"] == "http://store:7878/query"


def test_success_sends_no_sentry_event(sentry_capture):
    events, _ = sentry_capture
    make_client(reply(200, SELECT_JSON)).select("SELECT 1", "list")
    assert events == []


def test_one_span_per_request_with_failures(sentry_capture):
    _, transactions = sentry_capture
    client = make_client(reply(200, SELECT_JSON))
    failing = make_client(reply(500))
    with sentry_sdk.start_transaction(op="test", name="t"):
        client.select("SELECT 1", "list")
        failing.select("SELECT 1", "list")
    spans = [s for s in transactions[0]["spans"] if s["description"] == "store.request"]
    assert len(spans) == 2
    assert {s["op"] for s in spans} == {"http.client"}
    assert spans[0]["data"]["query.kind"] == "list"


def test_secrets_stay_out_of_logs_events_and_errors(sentry_capture):
    events, _ = sentry_capture
    secret_query = "SELECT * WHERE { ?s ?p 'BODY-MARKER' }"
    url = f"http://bob:{PASSWORD}@store:7878/query"
    client = make_client(reply(500, "boom"), url=url, auth_type="basic", username="bob", password=PASSWORD)
    with capture_logs() as logs:
        err = client.select(secret_query, "list")
    seen = repr(logs) + repr(events) + repr(err) + repr(client)
    assert PASSWORD not in seen
    assert "BODY-MARKER" not in seen
    assert "Basic " not in seen


def test_client_is_closed_after_the_context_ends():
    with make_client(reply(200, '{"boolean": true}')) as client:
        assert client.ask("health") is True
    with pytest.raises(RuntimeError):
        client.ask("health")
