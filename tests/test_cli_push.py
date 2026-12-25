import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

import pytest
import structlog
from typer.testing import CliRunner

from crystalia_collector.app import app
from crystalia_collector.store import command as command_module
from crystalia_collector.store.errors import StoreError
from tests.store.support import SHARED, ToyStore, jsonl, write_sized, write_survey

runner = CliRunner()
HINT = "pip install 'crystalia-collector[store]'"


@pytest.fixture(autouse=True)
def quiet_env(monkeypatch):
    for name in ("SENTRY_DSN", "SENTRY_ENVIRONMENT", "CRYSTALIA_STORE_CONFIG", "CRYSTALIA_STORE_PROFILE"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def temp_dir(tmp_path, monkeypatch):
    folder = tmp_path / "scratch"
    folder.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(folder))
    return folder


def write_config(tmp_path, toy):
    config = tmp_path / "store.toml"
    config.write_text(toy.config_text(), encoding="utf-8")
    return config


def invoke(path, config, *extra):
    return runner.invoke(app, ["push", str(path), "--profile", "lab", "--config", str(config), *extra])


def last_line(stdout):
    """The final JSON line; every line before it is progress."""
    *earlier, final = jsonl(stdout)
    assert {line["type"] for line in earlier} <= {"progress"}
    return final


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_a_push_prints_progress_lines_then_one_result_line(tmp_path, temp_dir):
    path = write_sized(tmp_path, 25_000)
    with ToyStore() as toy:
        outcome = invoke(path, write_config(tmp_path, toy))
        stored = len(toy.store)
    lines = jsonl(outcome.stdout)
    assert outcome.exit_code == 0
    assert [line["type"] for line in lines[:-1]] == ["progress"] * (len(lines) - 1)
    assert lines[-1]["type"] == "result"
    assert lines[-1]["triples_sent"] == 25_000
    assert lines[-1]["store_count_after"] == stored == 25_001
    sending = [line for line in lines if line.get("phase") == "sending"]
    assert sending[-1]["done"] == 25_000
    assert len(sending) >= 4
    assert all(set(line) == {"type", "phase", "done", "total"} for line in lines[:-1])


def test_a_refused_file_exits_11_with_the_path_and_changes_nothing(tmp_path, temp_dir):
    path = write_survey(tmp_path, edit=lambda text: text.replace("schema/4.0.0", "schema/3.0.0"))
    before = path.read_bytes()
    with ToyStore() as toy:
        outcome = invoke(path, write_config(tmp_path, toy))
        requests = toy.requests
    line = last_line(outcome.stdout)
    assert outcome.exit_code == 11
    assert (line["type"], line["kind"]) == ("error", "refused")
    assert str(path.resolve()) in line["message"]
    assert str(path.resolve()) in outcome.stderr
    assert path.read_bytes() == before
    assert requests == 0


def test_a_stopped_store_exits_10_with_the_path_and_changes_nothing(tmp_path, temp_dir):
    path = write_survey(tmp_path)
    before = path.read_bytes()
    with ToyStore() as toy:
        config = write_config(tmp_path, toy)
    config.write_text(config.read_text().replace(str(toy.port), str(free_port())), encoding="utf-8")
    outcome = invoke(path, config)
    line = last_line(outcome.stdout)
    assert outcome.exit_code == 10
    assert (line["type"], line["kind"]) == ("error", "unreachable")
    assert str(path.resolve()) in line["message"]
    assert path.read_bytes() == before


def test_the_logging_setup_is_restored_after_a_push(tmp_path, temp_dir):
    path = write_survey(tmp_path)
    before = structlog.get_config()["logger_factory"]
    with ToyStore() as toy:
        invoke(path, write_config(tmp_path, toy))
    assert structlog.get_config()["logger_factory"] is before


def test_a_crash_is_logged_sent_to_sentry_and_exits_10(tmp_path, temp_dir, monkeypatch):
    path = write_survey(tmp_path)
    captured = []

    def crash(*args, **kwargs):
        raise RuntimeError("planted crash")

    monkeypatch.setattr(command_module, "push", crash)
    monkeypatch.setattr(command_module.sentry_sdk, "capture_exception", captured.append)
    with ToyStore() as toy:
        outcome = invoke(path, write_config(tmp_path, toy))
    line = last_line(outcome.stdout)
    assert outcome.exit_code == 10
    assert (line["type"], line["kind"]) == ("error", "failed")
    assert "RuntimeError: planted crash" in line["message"]
    assert [str(exc) for exc in captured] == ["planted crash"]
    assert "Traceback" in outcome.stderr


@pytest.mark.parametrize("profile", ["lab", "absent"], ids=["no-config-file", "unknown-profile"])
def test_a_config_problem_exits_13(tmp_path, temp_dir, profile):
    path = write_survey(tmp_path)
    config = tmp_path / "store.toml"
    if profile == "absent":
        config.write_text('default_endpoint = "x"\n[endpoints.x]\nurl = "http://h/query"\n', encoding="utf-8")
    outcome = runner.invoke(app, ["push", str(path), "--profile", profile, "--config", str(config)])
    (line,) = jsonl(outcome.stdout)
    assert outcome.exit_code == 13
    assert (line["type"], line["kind"]) == ("error", "config")
    assert str(path.resolve()) in line["message"]


def test_a_push_without_the_store_extra_prints_the_pip_hint(tmp_path, monkeypatch):
    path = write_survey(tmp_path)
    monkeypatch.setitem(sys.modules, "crystalia_collector.store.command", None)
    outcome = runner.invoke(app, ["push", str(path), "--profile", "lab"])
    (line,) = jsonl(outcome.stdout)
    assert outcome.exit_code == 13
    assert (line["type"], line["kind"]) == ("error", "config")
    assert HINT in line["message"]
    assert HINT in outcome.stderr
    assert str(path.resolve()) in line["message"]


def test_the_profile_flag_picks_the_profile(tmp_path, monkeypatch):
    path = write_survey(tmp_path)
    seen = {}
    broken = StoreError("config", "config", "x", None, "nope", "")
    monkeypatch.setattr(command_module, "load_profile", lambda config, env: seen.update(env) or broken)
    runner.invoke(app, ["push", str(path), "--profile", "chosen"])
    assert seen["CRYSTALIA_STORE_PROFILE"] == "chosen"


def test_a_signal_handler_only_sets_the_flag_and_survives_repeats():
    flag = threading.Event()
    handler = command_module.cancel_handler(flag)
    handler(signal.SIGTERM, None)
    handler(signal.SIGINT, None)
    assert flag.is_set()


def test_the_progress_writer_limits_scan_lines_but_keeps_batch_lines(monkeypatch):
    clock = iter([0.0, 0.01, 0.02, 0.5, 0.51])
    monkeypatch.setattr(command_module.time, "monotonic", lambda: next(clock))
    out = []

    class Sink:
        def write(self, text):
            out.append(text)

        def flush(self):
            return None

    emit = command_module.ProgressWriter(Sink())
    emit("checking", 1, 100)
    emit("checking", 2, 100)
    emit("sending", 5, 100)
    emit("checking", 3, 100)
    emit("checking", 100, 100)
    assert [json.loads(text)["done"] for text in out] == [1, 5, 3, 100]


def spawn(path, config, prelude=""):
    env = {k: v for k, v in os.environ.items() if not k.startswith("SENTRY")}
    code = prelude + "from crystalia_collector.app import app; app()"
    args = [sys.executable, "-c", code, "push", str(path), "--profile", "lab", "--config", str(config)]
    return subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)


def wait_for(check, seconds=30):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.02)
    return False


def assert_signal_runs_cleanup(tmp_path, number, prelude=""):
    path = write_sized(tmp_path, 25_000)
    with ToyStore(hold=True) as toy:
        proc = spawn(path, write_config(tmp_path, toy), prelude)
        try:
            assert wait_for(lambda: toy.started >= 1)
            proc.send_signal(number)
            time.sleep(0.3)
            toy.release.set()
            stdout, stderr = proc.communicate(timeout=60)
        finally:
            toy.release.set()
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        updates = list(toy.updates)
        left = {str(q.subject) for q in toy.store}
    lines = jsonl(stdout)
    assert proc.returncode == 12, f"exit {proc.returncode}: {stderr}"
    assert lines[-1]["type"] == "cancelled"
    assert lines[-1]["triples_sent"] >= 10_000
    assert 0 < lines[-1]["triples_deleted"] < 20
    assert updates
    assert all(text.startswith("DELETE DATA {") for text in updates)
    assert not any("DELETE WHERE" in text for text in updates)
    assert f"<{SHARED}>" in left
    assert not {"<https://w3id.org/crystalia/data/s1>", "<https://w3id.org/crystalia/data/c1>"} & left
    assert any("/data/i/" in subject for subject in left)
    assert not any("/data/i/" in text for text in updates)
    assert not any(line["type"] == "result" for line in lines)


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGINT], ids=["sigterm", "sigint"])
def test_a_signal_during_the_batches_runs_cleanup_and_exits_12(tmp_path, temp_dir, number):
    assert_signal_runs_cleanup(tmp_path, number)


def test_a_planted_ignored_signal_fails_the_cleanup_check(tmp_path, temp_dir):
    with pytest.raises(AssertionError, match="exit -15"):
        assert_signal_runs_cleanup(tmp_path, signal.SIGTERM, "import signal; signal.signal = lambda *a: None\n")
