import json
import socket
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from crystalia_collector.app import app

runner = CliRunner()


def test_help():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "list" in result.output
    assert "annotate" in result.output
    assert "checksum" in result.output
    assert "combine" in result.output
    assert "test-sentry" in result.output


def test_combine(tmp_path):
    input_dir = tmp_path / "annotations"
    input_dir.mkdir()
    result = runner.invoke(app, ["combine", str(input_dir)])
    assert result.exit_code == 0


def test_test_sentry_no_dsn(monkeypatch):
    monkeypatch.delenv("CRYSTALIA_SENTRY_DSN", raising=False)
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    monkeypatch.setenv("CRYSTALIA_ENABLE_TELEMETRY", "false")
    from crystalia_collector.config import get_settings

    get_settings.cache_clear()
    result = runner.invoke(app, ["test-sentry"])
    get_settings.cache_clear()
    assert result.exit_code != 0
    assert "SENTRY_DSN" in result.output


def test_list_error_handling():
    with patch("crystalia_collector.app.list_dir", side_effect=RuntimeError("source error")):
        result = runner.invoke(app, ["list", "/some/path"])
    assert result.exit_code != 0


def test_checksum_error_handling():
    with patch("crystalia_collector.app.detect_source", side_effect=RuntimeError("source error")):
        result = runner.invoke(app, ["checksum", "s3://bucket/key"])
    assert result.exit_code != 0


def test_run_produces_output(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "test.txt").write_text("hello")
    output = tmp_path / "out.ttl"
    result = runner.invoke(app, ["run", str(data_dir), "-o", str(output)])
    assert result.exit_code == 0
    assert output.exists()


def test_run_s3_source_rejected():
    result = runner.invoke(app, ["run", "s3://bucket/prefix"])
    assert result.exit_code != 0


def test_run_summary_output(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "a.txt").write_text("alpha")
    output = tmp_path / "out.ttl"
    result = runner.invoke(app, ["run", str(data_dir), "-o", str(output)])
    assert result.exit_code == 0
    assert "Processed" in result.output


def test_run_in_help():
    result = runner.invoke(app, ["--help"])
    assert "run" in result.output


@pytest.fixture
def progress_listener():
    """A bound datagram socket; yields (path, drain) where drain returns decoded ticks."""
    with tempfile.TemporaryDirectory(dir="/tmp") as d:
        path = str(Path(d) / "p.sock")
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        sock.bind(path)
        sock.setblocking(False)

        def drain():
            ticks = []
            while True:
                try:
                    ticks.append(json.loads(sock.recv(65536)))
                except BlockingIOError:
                    return ticks

        yield path, drain
        sock.close()


@pytest.fixture
def sample_tree(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "a.txt").write_text("alpha")
    return data_dir


def test_run_progress_socket_option_delivers_ticks(tmp_path, sample_tree, progress_listener):
    path, drain = progress_listener
    args = ["run", str(sample_tree), "--method", "md5", "-o", str(tmp_path / "c.ttl")]
    result = runner.invoke(app, [*args, "--progress-socket", path])

    ticks = drain()
    assert result.exit_code == 0
    method_ticks = [t for t in ticks if t.get("event") == "method"]
    assert {t["unit"] for t in method_ticks} == {"files"}
    assert method_ticks[-1]["end"] is True
    assert ticks[0]["event"] == "run_start"
    assert ticks[-1]["event"] == "run_end"


def test_run_progress_socket_env_used_without_option(tmp_path, sample_tree, progress_listener, monkeypatch):
    path, drain = progress_listener
    monkeypatch.setenv("CRYSTALIA_PROGRESS_SOCKET", path)
    args = ["run", str(sample_tree), "--method", "md5", "-o", str(tmp_path / "c.ttl")]
    result = runner.invoke(app, args)

    assert result.exit_code == 0
    assert drain()[-1]["event"] == "run_end"


def test_run_progress_socket_without_listener_still_writes_catalog(tmp_path, sample_tree):
    output = tmp_path / "c.ttl"
    args = ["run", str(sample_tree), "--method", "md5", "-o", str(output)]
    result = runner.invoke(app, [*args, "--progress-socket", "/nonexistent/sock"])

    assert result.exit_code == 0
    assert output.exists()


def test_run_with_no_sink_writes_no_progress_json(tmp_path, sample_tree, monkeypatch):
    # The rich spinner is transient: it clears itself from stderr on exit, so
    # this only proves no sink means no progress JSON line, not spinner content.
    monkeypatch.delenv("CRYSTALIA_PROGRESS_SOCKET", raising=False)
    args = ["run", str(sample_tree), "--method", "md5", "-o", str(tmp_path / "c.ttl")]
    result = runner.invoke(app, args)

    assert result.exit_code == 0
    assert '"run_id"' not in result.stdout


def test_run_progress_socket_option_shows_no_spinner(tmp_path, sample_tree, progress_listener):
    path, _drain = progress_listener
    args = ["run", str(sample_tree), "--method", "md5", "-o", str(tmp_path / "c.ttl")]
    result = runner.invoke(app, [*args, "--progress-socket", path])

    assert result.exit_code == 0
    assert result.stderr == ""


def test_run_progress_socket_env_shows_no_spinner(tmp_path, sample_tree, progress_listener, monkeypatch):
    path, _drain = progress_listener
    monkeypatch.setenv("CRYSTALIA_PROGRESS_SOCKET", path)
    args = ["run", str(sample_tree), "--method", "md5", "-o", str(tmp_path / "c.ttl")]
    result = runner.invoke(app, args)

    assert result.exit_code == 0
    assert result.stderr == ""


def test_run_progress_json_writes_parseable_lines_and_no_spinner(tmp_path, sample_tree, monkeypatch):
    monkeypatch.delenv("CRYSTALIA_PROGRESS_SOCKET", raising=False)
    args = ["run", str(sample_tree), "--method", "md5", "-o", str(tmp_path / "c.ttl"), "--progress-json"]
    result = runner.invoke(app, args)

    assert result.exit_code == 0
    assert result.stderr == ""
    lines = [line for line in result.stdout.splitlines() if '"run_id"' in line]
    ticks = [json.loads(line) for line in lines]
    assert ticks
    assert ticks[0]["event"] == "run_start"
    assert ticks[-1]["event"] == "run_end"
