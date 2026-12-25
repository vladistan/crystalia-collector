import httpx
import pyoxigraph
import pytest
from structlog.testing import capture_logs

from crystalia_collector.store import push as push_module
from crystalia_collector.store.errors import PushError
from crystalia_collector.store.http import StoreClient
from crystalia_collector.store.push import PushResult, push
from tests.store.support import FakeStore, file_triples, write_ntriples, write_sized, write_survey
from tests.store.test_http import make_profile

END = "http://www.w3.org/ns/prov#endedAtTime"
XSD_DATE_TIME = "http://www.w3.org/2001/XMLSchema#dateTime"


def run(path, fake, progress=None, **over):
    client = fake.client(**over)
    return push(path, client.profile, progress, client=client)


def posted_triples(fake):
    quads = pyoxigraph.parse(fake.bodies("post")[0], format=pyoxigraph.RdfFormat.N_TRIPLES)
    return {(str(q.subject), str(q.predicate), str(q.object)) for q in quads}


def test_body_holds_every_triple_but_the_end_time(tmp_path, temp_dir):
    path = write_survey(tmp_path)
    fake = FakeStore()
    result = run(path, fake)
    expected = {t for t in file_triples(path) if t[1] != f"<{END}>"}
    assert isinstance(result, PushResult)
    assert posted_triples(fake) == expected
    assert result.triples_sent == len(expected)


def test_end_time_goes_last_with_its_own_datatype(tmp_path, temp_dir):
    path = write_survey(tmp_path)
    fake = FakeStore()
    run(path, fake)
    assert fake.kinds() == ["count", "ask", "post", "update", "count"]
    update = fake.bodies("update")[0]
    assert update.startswith("INSERT DATA {")
    assert '"2026-01-02T03:04:05+00:00"^^<' + XSD_DATE_TIME + ">" in update
    assert any(p == f"<{END}>" and o.endswith(XSD_DATE_TIME + ">") for _, p, o in fake.triples())


def test_counts_and_figures(tmp_path, temp_dir):
    path = write_survey(tmp_path)
    fake = FakeStore(preload=3)
    result = run(path, fake)
    assert result.store_count_before == 3
    assert result.store_count_after == 3 + result.triples_sent + 1
    assert result.store_count_after == len(fake.store)
    assert result.duration_ms >= 0
    assert fake.bodies("count")[0] == "SELECT (COUNT(*) AS ?n) WHERE { ?s ?p ?o }"


def test_second_push_of_the_same_file_adds_no_triples(tmp_path, temp_dir):
    path = write_survey(tmp_path)
    fake = FakeStore()
    first = run(path, fake)
    second = run(path, fake)
    assert second.store_count_before == first.store_count_after == second.store_count_after


def test_ask_runs_on_the_same_client_before_the_post(tmp_path, temp_dir, monkeypatch):
    path = write_survey(tmp_path)
    fake = FakeStore()
    client = fake.client()
    order = []
    ask, post = client.ask, client.gsp_post

    def spy_ask(query_kind):
        order.append("ask")
        return ask(query_kind)

    def spy_post(*args, **kwargs):
        order.append("post")
        return post(*args, **kwargs)

    monkeypatch.setattr(client, "ask", spy_ask)
    monkeypatch.setattr(client, "gsp_post", spy_post)
    push(path, client.profile, client=client)
    assert order == ["ask", "post"]


def test_post_goes_to_default_graph_as_ntriples(tmp_path, temp_dir, monkeypatch):
    path = write_survey(tmp_path)
    seen = []
    fake = FakeStore()
    monkeypatch.setattr(fake, "on_post", seen.append)
    run(path, fake)
    request = seen[0]
    assert request.method == "POST"
    assert request.url.params.get("default") == ""
    assert request.headers["content-type"] == "application/n-triples"


def test_body_restarts_at_byte_zero_on_every_iteration(tmp_path, temp_dir, monkeypatch):
    path = write_survey(tmp_path)
    fake = FakeStore()
    client = fake.client()
    original = client.gsp_post
    facts = []

    def spy(body, *args, **kwargs):
        facts.append(hasattr(body, "read"))
        facts.append(b"".join(body) == b"".join(body))
        return original(body, *args, **kwargs)

    monkeypatch.setattr(client, "gsp_post", spy)
    push(path, client.profile, client=client)
    assert facts == [False, True]
    assert posted_triples(fake)


def test_a_401_replay_sends_the_identical_bytes(tmp_path, temp_dir):
    path = write_survey(tmp_path)
    fake = FakeStore()
    fake.challenge_post = True
    result = run(path, fake, auth_type="digest", username="u", password="p")
    bodies = fake.bodies("post")
    assert isinstance(result, PushResult)
    assert len(bodies) == 2
    assert bodies[0] == bodies[1] != b""


def test_sending_reports_triples_up_to_the_body_count(tmp_path, temp_dir):
    path = write_survey(tmp_path)
    seen = []
    fake = FakeStore()
    run(path, fake, lambda *step: seen.append(step))
    phases = [phase for phase, _, _ in seen]
    assert set(phases) == {"checking", "writing", "sending"}
    assert phases == sorted(phases, key=["checking", "writing", "sending"].index)
    writing = [s for s in seen if s[0] == "writing"]
    assert writing[-1][1] == writing[-1][2] == path.stat().st_size
    sending = [s for s in seen if s[0] == "sending"]
    assert sending[0][1] == 0
    assert sending[-1][1] == sending[-1][2] == fake.bodies("post")[0].count(b"\n")


@pytest.mark.parametrize(
    ("break_at", "kind", "status"),
    [
        ("count_status", "http", 500),
        ("count_status", "rejected", 400),
        ("post_status", "http", 503),
        ("post_status", "rejected", 413),
        ("update_status", "http", 500),
    ],
    ids=["count-500", "count-400", "post-503", "post-413", "update-500"],
)
def test_store_failures_map_to_the_same_kind(tmp_path, temp_dir, break_at, kind, status):
    path = write_survey(tmp_path)
    fake = FakeStore()
    setattr(fake, break_at, status)
    result = run(path, fake)
    assert isinstance(result, PushError)
    assert result.kind == kind
    assert result.store_error.status == status
    assert result.path == str(path)
    assert str(path) in result.message


def test_end_time_failure_after_post_leaves_no_end_time(tmp_path, temp_dir):
    path = write_survey(tmp_path)
    fake = FakeStore()
    fake.update_status = 500
    run(path, fake)
    assert not any(p == f"<{END}>" for _, p, _ in fake.triples())
    assert fake.triples()


def test_an_unreadable_count_reply_is_an_http_error(tmp_path, temp_dir):
    path = write_survey(tmp_path)
    fake = FakeStore()
    fake.count_body = b'{"head":{"vars":["n"]},"results":{"bindings":[]}}'
    result = run(path, fake)
    assert isinstance(result, PushError)
    assert result.kind == "http"
    assert "count" in result.message
    assert fake.kinds() == ["count"]


@pytest.mark.parametrize(
    ("error", "kind", "hint"),
    [
        (httpx.ConnectError("down"), "unreachable", "Start the store"),
        (httpx.ReadTimeout("slow"), "timeout", "upload_timeout"),
    ],
    ids=["unreachable", "timeout"],
)
def test_transport_failures_map_to_the_same_kind(tmp_path, temp_dir, error, kind, hint):
    path = write_survey(tmp_path)

    def down(request):
        raise error

    client = StoreClient(make_profile(), transport=httpx.MockTransport(down))
    result = push(path, client.profile, client=client)
    assert isinstance(result, PushError)
    assert result.kind == kind
    assert hint in result.message
    assert str(path) in result.message
    assert list(temp_dir.iterdir()) == []


def test_a_401_without_a_working_login_is_an_auth_error(tmp_path, temp_dir):
    path = write_survey(tmp_path)
    client = StoreClient(make_profile(), transport=httpx.MockTransport(lambda request: httpx.Response(401)))
    result = push(path, client.profile, client=client)
    assert isinstance(result, PushError)
    assert result.kind == "auth"


def test_push_builds_its_own_client_when_none_is_given(tmp_path, temp_dir):
    path = write_survey(tmp_path, edit=lambda text: text.replace("schema/4.0.0", "schema/3.0.0"))
    result = push(path, make_profile())
    assert result.kind == "refused"


def test_success_logs_one_line_without_secrets(tmp_path, temp_dir):
    path = write_survey(tmp_path)
    fake = FakeStore()
    with capture_logs() as logs:
        result = run(path, fake, password="s3cret-pw")
    lines = [entry for entry in logs if entry["event"] == "store.push"]
    assert len(lines) == 1
    line = lines[0]
    assert line["log_level"] == "info"
    assert line["triples_sent"] == result.triples_sent
    assert line["store_count_after"] == result.store_count_after
    assert "duration_ms" in line
    assert "s3cret-pw" not in str(line)


@pytest.mark.parametrize(("status", "level"), [(500, "error"), (401, "warning")], ids=["server-error", "auth"])
def test_failure_logs_at_the_http_levels(tmp_path, temp_dir, status, level):
    path = write_survey(tmp_path)
    fake = FakeStore()
    fake.count_status = status
    with capture_logs() as logs:
        run(path, fake)
    lines = [entry for entry in logs if entry["event"] == "store.push"]
    assert [line["log_level"] for line in lines] == [level]


def test_a_failed_ask_stops_before_the_post(tmp_path, temp_dir):
    path = write_survey(tmp_path)
    fake = FakeStore()
    fake.ask_status = 503
    result = run(path, fake)
    assert isinstance(result, PushError)
    assert result.kind == "http"
    assert fake.kinds() == ["count", "ask"]
    assert list(temp_dir.iterdir()) == []


def test_an_ntriples_file_pushes_the_same_triples(tmp_path, temp_dir):
    path = write_ntriples(tmp_path)
    fake = FakeStore()
    result = run(path, fake)
    assert isinstance(result, PushResult)
    assert result.triples_sent == len(posted_triples(fake))


def assert_end_time_after_every_batch(tmp_path):
    fake = FakeStore()
    result = run(write_sized(tmp_path, 25_000), fake)
    kinds = fake.kinds()
    assert isinstance(result, PushResult)
    assert kinds.count("post") == 3
    assert kinds.count("update") == 1
    assert kinds.index("update") > max(i for i, kind in enumerate(kinds) if kind == "post")
    assert kinds[-1] == "count"


def test_end_time_runs_only_after_every_batch_returned(tmp_path, temp_dir):
    assert_end_time_after_every_batch(tmp_path)


def test_a_planted_early_end_time_fails_the_order_check(tmp_path, temp_dir, monkeypatch):
    real = push_module._send_batches

    def early(path, batches, client, progress, cancel):
        client.update(f'INSERT DATA {{ <http://s> <{END}> "2026-01-01T00:00:00Z" }}', "end-time")
        return real(path, batches, client, progress, cancel)

    monkeypatch.setattr(push_module, "_send_batches", early)
    with pytest.raises(AssertionError):
        assert_end_time_after_every_batch(tmp_path)


def refuse_connection(request):
    raise httpx.ConnectError("down")


@pytest.mark.parametrize("number", [1, 3], ids=["first", "last"])
@pytest.mark.parametrize("failure", ["status", "transport"])
def test_a_failed_batch_sends_no_end_time_and_no_delete(tmp_path, temp_dir, failure, number):
    path = write_sized(tmp_path, 70_000 if number == 1 else 25_000)
    fake = FakeStore()
    fake.fail_post_at = number
    if failure == "transport":
        fake.fail_post_at = 0
        fake.on_post = lambda request: refuse_connection(request) if len(fake.bodies("post")) == number else None
    result = run(path, fake)
    assert isinstance(result, PushError)
    assert "update" not in fake.kinds()
    assert str(path) in result.message
    assert list(temp_dir.iterdir()) == []
    assert not any(p == f"<{END}>" for _, p, _ in fake.triples())
    if number == 1:
        assert fake.kinds().count("post") <= 5


def test_a_whole_file_retry_completes_a_survey_after_a_failed_batch(tmp_path, temp_dir):
    path = write_sized(tmp_path, 25_000)
    fake = FakeStore()
    fake.fail_post_at = 2
    assert isinstance(run(path, fake), PushError)
    hidden = len(fake.store)
    fake.fail_post_at = 0
    result = run(path, fake)
    assert isinstance(result, PushResult)
    assert hidden < len(fake.store) == 25_001
    assert fake.triples() >= {t for t in file_triples(path) if t[1] != f"<{END}>"}
    assert any(p == f"<{END}>" for _, p, _ in fake.triples())
