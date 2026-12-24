import pytest

from crystalia_collector.store.errors import PushError
from crystalia_collector.store.push import PushResult, push
from tests.store.support import FakeStore, write_survey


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
def test_cancel_removes_the_body_and_sends_no_end_time(tmp_path, temp_dir, stop_after):
    path = write_survey(tmp_path)
    fake = FakeStore()
    result = run(path, fake, cancel=lambda: stop_after is None or stop_after in fake.kinds())
    assert isinstance(result, PushError)
    assert result.kind == "cancelled"
    assert result.store_error is None
    assert "update" not in fake.kinds()
    assert list(temp_dir.iterdir()) == []
    assert not fake.triples()


def test_cancel_before_the_first_read_sends_nothing(tmp_path, temp_dir):
    path = write_survey(tmp_path)
    fake = FakeStore()
    result = run(path, fake, cancel=lambda: True)
    assert result.kind == "cancelled"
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
