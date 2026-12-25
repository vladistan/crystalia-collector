import threading
import time
from collections import Counter

import pytest

from crystalia_collector.store import http as http_module
from crystalia_collector.store import push as push_module
from crystalia_collector.store.push import PushResult, push
from tests.store.support import FakeStore, file_triples, parse_nt, write_sized

END = "http://www.w3.org/ns/prov#endedAtTime"


def run(path, fake):
    client = fake.client()
    return push(path, client.profile, client=client)


def counted_lines(fake):
    return [body.count(b"\n") for body in fake.bodies("post")]


def assert_default_query_on_every_batch(tmp_path):
    fake = FakeStore()
    queries = []
    fake.on_post = lambda request: queries.append(request.url.query)
    result = run(write_sized(tmp_path, 25_000), fake)
    assert isinstance(result, PushResult)
    assert len(queries) == 3
    assert all(query == b"default" for query in queries)


def assert_at_most_five_in_flight(tmp_path):
    fake = FakeStore()
    lock = threading.Lock()
    live = {"now": 0, "peak": 0}

    def on_post(request):
        with lock:
            live["now"] += 1
            live["peak"] = max(live["peak"], live["now"])
        time.sleep(0.05)
        with lock:
            live["now"] -= 1

    fake.on_post = on_post
    result = run(write_sized(tmp_path, 70_000), fake)
    assert isinstance(result, PushResult)
    assert len(fake.bodies("post")) == 7
    assert live["peak"] == 5


def test_a_25000_triple_body_goes_as_three_batches(tmp_path, temp_dir):
    path = write_sized(tmp_path, 25_000)
    fake = FakeStore()
    result = run(path, fake)
    assert isinstance(result, PushResult)
    assert sorted(counted_lines(fake)) == [5_000, 10_000, 10_000]
    assert result.triples_sent == 25_000
    sent = set().union(*(parse_nt(body) for body in fake.bodies("post")))
    assert sent == {t for t in file_triples(path) if t[1] != f"<{END}>"}
    assert not any(p == f"<{END}>" for _, p, _ in sent)


def test_at_most_five_batches_are_in_flight(tmp_path, temp_dir):
    assert_at_most_five_in_flight(tmp_path)


def test_every_batch_url_keeps_the_default_query(tmp_path, temp_dir):
    assert_default_query_on_every_batch(tmp_path)


def test_ask_runs_before_the_first_batch(tmp_path, temp_dir):
    fake = FakeStore()
    run(write_sized(tmp_path, 25_000), fake)
    kinds = fake.kinds()
    assert kinds[:2] == ["count", "ask"]
    assert kinds.index("ask") < kinds.index("post")


def test_a_401_replay_resends_one_batch_from_byte_zero(tmp_path, temp_dir):
    path = write_sized(tmp_path, 25_000)
    fake = FakeStore()
    fake.challenge_post = True
    client = fake.client(auth_type="digest", username="u", password="p")
    result = push(path, client.profile, client=client)
    assert isinstance(result, PushResult)
    seen = Counter(fake.bodies("post"))
    assert len(fake.bodies("post")) == 4
    assert sorted(seen.values()) == [1, 1, 2]
    assert len(fake.store) == 25_000 + 1


def test_a_second_push_of_the_same_file_adds_no_triples(tmp_path, temp_dir):
    path = write_sized(tmp_path, 25_000)
    fake = FakeStore()
    first = run(path, fake)
    second = run(path, fake)
    assert second.store_count_before == first.store_count_after == second.store_count_after
    assert len(fake.store) == 25_001


@pytest.mark.parametrize(
    ("defect", "check"),
    [
        ("peak", assert_at_most_five_in_flight),
        ("query", assert_default_query_on_every_batch),
    ],
    ids=["eight-in-flight", "default-dropped"],
)
def test_planted_defects_fail_their_check(tmp_path, temp_dir, monkeypatch, defect, check):
    if defect == "peak":
        monkeypatch.setattr(push_module, "MAX_IN_FLIGHT", 8)
    else:
        monkeypatch.setattr(http_module, "gsp_target", lambda url, graph: url)
    with pytest.raises(AssertionError):
        check(tmp_path)


@pytest.mark.parametrize(
    ("url", "graph", "target"),
    [
        ("http://s/store", None, "http://s/store?default"),
        ("http://s/store?a=1", None, "http://s/store?a=1&default"),
        ("http://s/store", "http://g/1", "http://s/store?graph=http%3A%2F%2Fg%2F1"),
    ],
    ids=["plain", "with-query", "named-graph"],
)
def test_gsp_target_keeps_an_existing_query(url, graph, target):
    assert http_module.gsp_target(url, graph) == target
