import hashlib
import tracemalloc

import pyoxigraph
import pytest

from crystalia_collector.store.push import CATALOG, CHUNK, SURVEY, PushResult, _Facts, push
from tests.store.support import DigestServer, expected_body, write_big_survey

SLACK = 1024
ONE_MIB = 1024 * 1024
RDF_TYPE = pyoxigraph.NamedNode("http://www.w3.org/1999/02/22-rdf-syntax-ns#type")


def push_to(server, path):
    return push(path, server.profile())


def test_digest_body_arrives_in_bounded_chunks(tmp_path, temp_dir):
    path = write_big_survey(tmp_path, size=300 * 1024)
    expected = expected_body(path)
    with DigestServer(keep_body=True) as server:
        result = push_to(server, path)
    assert isinstance(result, PushResult)
    (attempt,) = server.attempts
    assert len(attempt.chunks) > 1
    assert max(attempt.chunks) <= CHUNK + SLACK
    assert attempt.kept == expected


def test_stale_nonce_replays_the_whole_body_once(tmp_path, temp_dir):
    path = write_big_survey(tmp_path, size=300 * 1024)
    expected = expected_body(path)
    with DigestServer(stale_first_post=True, keep_body=True) as server:
        result = push_to(server, path)
    assert isinstance(result, PushResult)
    assert len(server.attempts) == 2
    assert [a.size for a in server.attempts] == [len(expected)] * 2
    assert [a.digest.hexdigest() for a in server.attempts] == [hashlib.md5(expected).hexdigest()] * 2
    assert list(temp_dir.iterdir()) == []


def test_large_push_keeps_memory_bounded(tmp_path, temp_dir):
    path = write_big_survey(tmp_path, megabytes=15)
    with DigestServer() as server:
        tracemalloc.start()
        try:
            result = push_to(server, path)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
    assert isinstance(result, PushResult)
    assert len(server.attempts) > 1
    assert sum(attempt.size for attempt in server.attempts) > 8 * ONE_MIB
    assert max(max(attempt.chunks) for attempt in server.attempts) < ONE_MIB
    assert peak < 8 * ONE_MIB


@pytest.mark.parametrize("kind", ["Item", "Run", "Descriptor"])
def test_check_pass_ignores_other_typed_subjects(kind):
    facts = _Facts()
    other = pyoxigraph.NamedNode(f"https://w3id.org/crystalia/{kind}")
    for number in range(100_000):
        subject = pyoxigraph.NamedNode(f"https://example.org/i/{number}")
        facts.take(pyoxigraph.Quad(subject, RDF_TYPE, other))
    assert facts.types == {}


def test_check_pass_keeps_catalog_and_survey_subjects():
    facts = _Facts()
    for kind in (CATALOG, SURVEY):
        subject = pyoxigraph.NamedNode(f"https://example.org/{kind[-6:]}")
        facts.take(pyoxigraph.Quad(subject, RDF_TYPE, pyoxigraph.NamedNode(kind)))
    assert set(facts.types) == {CATALOG, SURVEY}
