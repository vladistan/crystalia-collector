"""Tests for progress.py: throttle, sinks and sink selection."""

import json
import socket
import tempfile
from pathlib import Path

import pytest
import structlog

from crystalia_collector.progress import (
    ProgressEmitter,
    ProgressTick,
    SocketSink,
    StdoutSink,
    resolve_sink,
)


class FakeSink:
    def __init__(self) -> None:
        self.ticks: list[ProgressTick] = []

    def send(self, tick: ProgressTick) -> None:
        self.ticks.append(tick)


class FakeClock:
    def __init__(self, start: float = 0.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now


def test_throttle_emits_at_count_step():
    sink = FakeSink()
    clock = FakeClock()
    emitter = ProgressEmitter(sink, clock, count_step=200, time_step=1e9)
    for done in range(1, 1001):
        emitter.tick("md5", "file", total=1000, done=done)
    assert [t.done for t in sink.ticks] == [1, 201, 401, 601, 801, 1000]


def test_throttle_emits_every_tick_past_time_step():
    sink = FakeSink()
    clock = FakeClock()
    emitter = ProgressEmitter(sink, clock, count_step=1_000_000, time_step=1.0)
    for done in range(1, 5):
        clock.now = float(done)
        emitter.tick("md5", "file", total=10, done=done)
    assert [t.done for t in sink.ticks] == [1, 2, 3, 4]


def test_done_equals_total_always_emits():
    sink = FakeSink()
    clock = FakeClock()
    emitter = ProgressEmitter(sink, clock, count_step=1_000_000, time_step=1e9)
    emitter.tick("md5", "file", total=5, done=5)
    assert sink.ticks[-1].done == 5
    assert sink.ticks[-1].total == 5


def test_zero_total_stream_emits_one_tick():
    sink = FakeSink()
    clock = FakeClock()
    emitter = ProgressEmitter(sink, clock)
    emitter.tick("glimpse-full", "file", total=0, done=0)
    assert len(sink.ticks) == 1
    assert sink.ticks[0].total == 0


def test_new_stream_emits_first_tick():
    sink = FakeSink()
    clock = FakeClock()
    emitter = ProgressEmitter(sink, clock, count_step=1_000_000, time_step=1e9)
    emitter.tick("md5", "file", total=100, done=1)
    emitter.tick("glimpse-full", "file", total=50, done=1)
    assert len(sink.ticks) == 2
    assert {t.method_id for t in sink.ticks} == {"md5", "glimpse-full"}


def test_run_id_fixed_per_emitter_distinct_across_emitters():
    sink = FakeSink()
    clock = FakeClock()
    emitter_a = ProgressEmitter(sink, clock)
    emitter_a.tick("md5", "file", total=10, done=1)
    emitter_a.tick("md5", "file", total=10, done=10)
    emitter_b = ProgressEmitter(sink, clock)
    emitter_b.tick("md5", "file", total=10, done=1)
    ids = {t.run_id for t in sink.ticks}
    assert sink.ticks[0].run_id == sink.ticks[1].run_id
    assert len(ids) == 2


def test_run_id_env_override(monkeypatch):
    monkeypatch.setenv("CRYSTALIA_PROGRESS_RUN_ID", "viz-run-42")
    sink = FakeSink()
    clock = FakeClock()
    emitter = ProgressEmitter(sink, clock)
    emitter.tick("md5", "file", total=10, done=1)
    assert sink.ticks[0].run_id == "viz-run-42"


def test_end_sends_tick_even_when_throttle_would_drop_it():
    sink = FakeSink()
    clock = FakeClock()
    emitter = ProgressEmitter(sink, clock, count_step=1_000_000, time_step=1e9)
    emitter.tick("md5", "file", total=1000, done=1)
    emitter.end("md5", "file", total=1000, done=2)
    assert sink.ticks[-1].end is True
    assert sink.ticks[-1].done == 2


def test_socket_sink_delivers_one_payload_per_send():
    with tempfile.TemporaryDirectory() as tmp:
        sock_path = str(Path(tmp) / "progress.sock")
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        listener.bind(sock_path)
        listener.settimeout(1.0)
        try:
            sink = SocketSink(sock_path)
            sink.send(ProgressTick("r", 1, "md5", "file", 10, 5))
            data, _ = listener.recvfrom(4096)
            payload = json.loads(data)
            assert payload["method_id"] == "md5"
            assert payload["done"] == 5
        finally:
            listener.close()


def test_socket_sink_with_no_listener_logs_once_and_does_not_raise():
    with tempfile.TemporaryDirectory() as tmp, structlog.testing.capture_logs() as logs:
        sock_path = str(Path(tmp) / "nobody-home.sock")
        sink = SocketSink(sock_path)
        sink.send(ProgressTick("r", 1, "md5", "file", 10, 5))
        sink.send(ProgressTick("r", 1, "md5", "file", 10, 6))
    warnings = [log for log in logs if log.get("event") == "progress_send_failed"]
    assert len(warnings) == 1


@pytest.mark.parametrize(
    ("env_sock_name", "cli_sock_name", "expected_sock_name"),
    [
        ("env.sock", "cli.sock", "cli.sock"),
        ("env.sock", None, "env.sock"),
    ],
)
def test_resolve_sink_prefers_cli_path_then_env(
    monkeypatch,
    env_sock_name,
    cli_sock_name,
    expected_sock_name,
):
    # AF_UNIX paths are capped at ~108 bytes; pytest's nested tmp_path is too long.
    with tempfile.TemporaryDirectory() as short_dir:
        monkeypatch.setenv("CRYSTALIA_PROGRESS_SOCKET", str(Path(short_dir) / env_sock_name))
        cli_path = str(Path(short_dir) / cli_sock_name) if cli_sock_name else None
        sink = resolve_sink(cli_path)

        listener = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        listener.bind(str(Path(short_dir) / expected_sock_name))
        listener.settimeout(1.0)
        try:
            sink.send(ProgressTick("r", 1, "md5", "file", 10, 5))
            data, _ = listener.recvfrom(4096)
            assert json.loads(data)["done"] == 5
        finally:
            listener.close()


def test_resolve_sink_falls_back_to_stdout(monkeypatch):
    monkeypatch.delenv("CRYSTALIA_PROGRESS_SOCKET", raising=False)
    sink = resolve_sink(None)
    assert isinstance(sink, StdoutSink)


def test_stdout_sink_writes_one_parseable_json_line(capsys):
    sink = StdoutSink()
    sink.send(ProgressTick("r", 1, "md5", "file", 10, 5))
    out = capsys.readouterr().out
    lines = [line for line in out.splitlines() if line]
    assert len(lines) == 1
    payload = json.loads(lines[0])
    assert payload["run_id"] == "r"
    assert payload["done"] == 5
