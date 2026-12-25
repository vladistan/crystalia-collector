import math

import pytest

from crystalia_collector.store import push as push_module
from crystalia_collector.store.errors import PushError
from crystalia_collector.store.push import PushCancelled, PushResult, push
from tests.store.support import (
    CATALOG_IRI,
    SHARED,
    SURVEY_IRI,
    FakeStore,
    file_triples,
    parse_nt,
    preload_second_survey,
    write_sized,
    write_survey,
)


def run(path, fake, progress=None, cancel=None):
    client = fake.client()
    return push(path, client.profile, progress, client=client, cancel=cancel)


def seen_during_post(fake, found):
    def on_post(request):
        files = list(found["dir"].iterdir())
        found["files"] = [(f.name, f.stat().st_mode & 0o777) for f in files]

    fake.on_post = on_post


def test_temp_body_is_private_and_removed_on_success(tmp_path, temp_dir):
    path = write_survey(tmp_path)
    fake = FakeStore()
    found = {"dir": temp_dir}
    seen_during_post(fake, found)
    result = run(path, fake)
    assert isinstance(result, PushResult)
    assert len(found["files"]) == 1
    assert found["files"][0][1] == 0o600
    assert list(temp_dir.iterdir()) == []


@pytest.mark.parametrize("failing", ["post_status", "update_status", "count_status"], ids=["post", "end-time", "count"])
def test_temp_body_is_removed_after_a_store_failure(tmp_path, temp_dir, failing):
    path = write_survey(tmp_path)
    fake = FakeStore()
    setattr(fake, failing, 500)
    result = run(path, fake)
    assert isinstance(result, PushError)
    assert list(temp_dir.iterdir()) == []


def test_a_late_count_failure_removes_the_body(tmp_path, temp_dir):
    path = write_survey(tmp_path)
    fake = FakeStore()
    fake.fail_count_number = 2
    result = run(path, fake)
    assert isinstance(result, PushError)
    assert result.kind == "http"
    assert list(temp_dir.iterdir()) == []


@pytest.mark.parametrize("stop_after", [None, "ask"], ids=["at-start", "after-ask"])
def test_cancel_before_the_first_batch_sends_nothing(tmp_path, temp_dir, stop_after):
    path = write_survey(tmp_path)
    fake = FakeStore()
    result = run(path, fake, cancel=lambda: stop_after is None or stop_after in fake.kinds())
    assert isinstance(result, PushCancelled)
    assert (result.triples_sent, result.triples_deleted) == (0, 0)
    assert "update" not in fake.kinds()
    assert "post" not in fake.kinds()
    assert list(temp_dir.iterdir()) == []
    assert not fake.triples()


def test_cancel_before_the_first_read_sends_nothing(tmp_path, temp_dir):
    path = write_survey(tmp_path)
    fake = FakeStore()
    result = run(path, fake, cancel=lambda: True)
    assert isinstance(result, PushCancelled)
    assert fake.requests == []


def test_an_unexpected_exception_still_removes_the_body(tmp_path, temp_dir):
    path = write_survey(tmp_path)
    fake = FakeStore()

    def explode(phase, done, total):
        if phase == "sending":
            raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        run(path, fake, progress=explode)
    assert list(temp_dir.iterdir()) == []
    assert "update" not in fake.kinds()


CATALOG_IRI_2 = "https://w3id.org/crystalia/data/c2"
SURVEY_IRI_2 = "https://w3id.org/crystalia/data/s2"
SHARED_SUBJECTS = ("/data/i/", SHARED)


def owned_subjects():
    return {f"<{SURVEY_IRI}>", f"<{CATALOG_IRI}>"}


def assert_cancel_deletes_exactly_the_sent_owned_triples(tmp_path):
    path = write_sized(tmp_path, 25_000, notes=2_500)
    fake = FakeStore()
    preload_second_survey(fake)
    before = fake.triples()
    seen = []
    result = run(path, fake, progress=lambda *step: seen.append(step), cancel=lambda: "post" in fake.kinds())
    sent = set().union(*(parse_nt(body) for body in fake.bodies("post")))
    mine = owned_subjects()
    gone = {t for t in sent if t[0] in mine}
    deletes = fake.bodies("update")
    assert isinstance(result, PushCancelled)
    assert result.triples_sent == sum(body.count(b"\n") for body in fake.bodies("post"))
    assert result.triples_deleted == len(gone) > 2_500
    assert len(deletes) == math.ceil(len(gone) / 1000)
    assert all(text.startswith("DELETE DATA {") for text in deletes)
    assert not any("DELETE WHERE" in text for text in deletes)
    assert not any("INSERT" in text for text in deletes)
    assert fake.triples() == (before | sent) - gone
    shared = {t for t in before if t[0] == f"<{SHARED}>"}
    assert shared and shared <= fake.triples()
    assert seen[-1] == ("deleting", len(gone), len(gone))


def test_cancel_deletes_exactly_the_sent_survey_owned_triples(tmp_path, temp_dir):
    assert_cancel_deletes_exactly_the_sent_owned_triples(tmp_path)
    assert list(temp_dir.iterdir()) == []


def assert_cancel_spares_the_other_survey(tmp_path):
    first = write_sized(tmp_path, 25_000, name="a.ttl", tag="1")
    second = write_sized(tmp_path, 25_000, name="b.ttl", tag="2")
    assert CATALOG_IRI != CATALOG_IRI_2
    fake = FakeStore()
    assert isinstance(run(first, fake), PushResult)
    kept = fake.triples()
    posted = len(fake.bodies("post"))
    assert kept >= {t for t in file_triples(first) if not t[1].endswith("endedAtTime>")}
    result = run(second, fake, cancel=lambda: len(fake.bodies("post")) > posted)
    assert isinstance(result, PushCancelled)
    deletes = fake.bodies("update")
    assert deletes
    touched = [text for text in deletes if any(mark in text for mark in SHARED_SUBJECTS)]
    assert not touched, "a delete touched shared subjects"
    assert not any("DELETE WHERE" in text for text in deletes)
    assert kept <= fake.triples(), "a triple of the first survey is gone"
    left = {t[0] for t in fake.triples()}
    assert not {f"<{SURVEY_IRI_2}>", f"<{CATALOG_IRI_2}>"} & left, "the second survey node is left"


def test_cancel_spares_items_and_descriptors_shared_with_another_survey(tmp_path, temp_dir):
    assert_cancel_spares_the_other_survey(tmp_path)
    assert list(temp_dir.iterdir()) == []


def delete_where(lines):
    return "DELETE WHERE {" + b"".join(lines).decode() + "}"


def also_items(subject, subjects):
    return subject in subjects or b"/data/i/" in subject


MESSAGES = {
    "skip-cleanup": r"assert 0 == 2505",
    "delete-shared": r"assert 25000 == 2505",
    "delete-where": r"assert False",
}


@pytest.mark.parametrize("defect", list(MESSAGES))
def test_planted_defects_fail_the_cleanup_check(tmp_path, temp_dir, monkeypatch, defect):
    if defect == "skip-cleanup":
        monkeypatch.setattr(push_module, "_cleanup", lambda *args, **kwargs: 0)
    elif defect == "delete-shared":
        monkeypatch.setattr(push_module, "_is_owned", lambda subject, subjects: True)
    else:
        monkeypatch.setattr(push_module, "_delete_text", delete_where)
    with pytest.raises(AssertionError, match=MESSAGES[defect]):
        assert_cancel_deletes_exactly_the_sent_owned_triples(tmp_path)


def test_a_cleanup_that_deletes_items_fails_the_shared_item_check(tmp_path, temp_dir, monkeypatch):
    monkeypatch.setattr(push_module, "_is_owned", also_items)
    with pytest.raises(AssertionError, match="touched shared subjects"):
        assert_cancel_spares_the_other_survey(tmp_path)


def test_a_failed_delete_returns_the_store_error_and_removes_the_body(tmp_path, temp_dir):
    path = write_sized(tmp_path, 25_000)
    fake = FakeStore()
    fake.update_status = 500
    result = run(path, fake, cancel=lambda: "post" in fake.kinds())
    assert isinstance(result, PushError)
    assert result.kind == "http"
    assert str(path) in result.message
    assert list(temp_dir.iterdir()) == []
