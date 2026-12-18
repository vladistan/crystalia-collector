"""Tests for progress.py: event dispatch, throttle, sinks and sink selection."""

import json
import socket
import tempfile
from pathlib import Path

import pytest
import structlog

from crystalia_collector.progress import (
    CombineTick,
    MethodTick,
    ProgressEmitter,
    RunEndTick,
    RunStartTick,
    SocketSink,
    StartupTick,
    StdoutSink,
    resolve_sink,
)


class FakeSink:
    def __init__(self) -> None:
        self.payloads: list[dict[str, object]] = []

    def send(self, payload: dict[str, object]) -> None:
        self.payloads.append(payload)


class FakeClock:
    def __init__(self, start: float = 0.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now


def test_run_start_always_sent():
    sink = FakeSink()
    emitter = ProgressEmitter(sink, FakeClock())
    emitter.send(RunStartTick(methods=["md5"], phases=["startup", "md5", "combine"]))
    assert sink.payloads[0]["event"] == "run_start"
    assert sink.payloads[0]["methods"] == ["md5"]
    assert sink.payloads[0]["phases"] == ["startup", "md5", "combine"]


def test_run_end_always_sent():
    sink = FakeSink()
    emitter = ProgressEmitter(sink, FakeClock())
    emitter.send(RunEndTick(status="ok", succeeded=3, failed=0))
    assert sink.payloads[0] == {
        "run_id": sink.payloads[0]["run_id"],
        "pid": sink.payloads[0]["pid"],
        "event": "run_end",
        "status": "ok",
        "succeeded": 3,
        "failed": 0,
    }


def test_method_throttle_emits_at_count_step():
    sink = FakeSink()
    clock = FakeClock()
    emitter = ProgressEmitter(sink, clock, count_step=200, time_step=1e9)
    for done in range(1, 1001):
        emitter.send(MethodTick("md5", "files", total=1000, done=done))
    assert [p["done"] for p in sink.payloads] == [1, 201, 401, 601, 801, 1000]


def test_method_throttle_emits_every_tick_past_time_step():
    sink = FakeSink()
    clock = FakeClock()
    emitter = ProgressEmitter(sink, clock, count_step=1_000_000, time_step=1.0)
    for done in range(1, 5):
        clock.now = float(done)
        emitter.send(MethodTick("md5", "files", total=10, done=done))
    assert [p["done"] for p in sink.payloads] == [1, 2, 3, 4]


def test_method_done_equals_total_always_emits():
    sink = FakeSink()
    emitter = ProgressEmitter(sink, FakeClock(), count_step=1_000_000, time_step=1e9)
    emitter.send(MethodTick("md5", "files", total=5, done=5))
    assert sink.payloads[-1]["done"] == 5
    assert sink.payloads[-1]["total"] == 5


def test_method_zero_total_stream_emits_one_event():
    sink = FakeSink()
    emitter = ProgressEmitter(sink, FakeClock())
    emitter.send(MethodTick("glimpse-full", "files", total=0, done=0))
    assert len(sink.payloads) == 1
    assert sink.payloads[0]["total"] == 0


def test_combine_percent_floor_caps_events_on_a_large_slow_total():
    sink = FakeSink()
    clock = FakeClock()
    # time_step alone would fire on every tick (clock advances 1s each time);
    # the 5% floor on a 69758-item total keeps a full run near 20 events.
    emitter = ProgressEmitter(sink, clock, count_step=200, time_step=1.0, percent_step=0.05)
    total = 69758
    for done in range(1, total + 1):
        clock.now += 1.0
        emitter.send(CombineTick(total, done))
    assert len(sink.payloads) <= 22


def test_method_percent_floor_overrides_time_due_on_large_total():
    sink = FakeSink()
    clock = FakeClock()
    emitter = ProgressEmitter(sink, clock, count_step=1_000_000, time_step=0.1, percent_step=0.05)
    total = 1000
    for done in range(1, 101):
        clock.now += 0.1
        emitter.send(MethodTick("md5", "files", total, done))
    # 5% of 1000 is 50; despite time_due firing every tick, only the first
    # tick and the one at done=51 cross the percent floor within this range.
    assert [p["done"] for p in sink.payloads] == [1, 51]


def test_method_percent_floor_does_not_tighten_small_totals():
    sink = FakeSink()
    clock = FakeClock()
    emitter = ProgressEmitter(sink, clock, count_step=1_000_000, time_step=1.0, percent_step=0.05)
    for done in range(1, 5):
        clock.now = float(done)
        emitter.send(MethodTick("md5", "files", total=10, done=done))
    # 5% of 10 rounds down to a 1-item floor, so every advancing tick emits.
    assert [p["done"] for p in sink.payloads] == [1, 2, 3, 4]


def test_method_and_phase_streams_have_separate_throttle_state():
    sink = FakeSink()
    clock = FakeClock()
    emitter = ProgressEmitter(sink, clock, count_step=1_000_000, time_step=1e9)
    emitter.send(MethodTick("md5", "files", total=100, done=1))
    emitter.send(CombineTick(total=50, done=1))
    assert len(sink.payloads) == 2
    assert {p["event"] for p in sink.payloads} == {"method", "phase"}


def test_new_method_stream_emits_first_event():
    sink = FakeSink()
    emitter = ProgressEmitter(sink, FakeClock(), count_step=1_000_000, time_step=1e9)
    emitter.send(MethodTick("md5", "files", total=100, done=1))
    emitter.send(MethodTick("glimpse-full", "files", total=50, done=1))
    assert len(sink.payloads) == 2
    assert {p["method_id"] for p in sink.payloads} == {"md5", "glimpse-full"}


def test_method_end_sends_event_even_when_throttle_would_drop_it():
    sink = FakeSink()
    emitter = ProgressEmitter(sink, FakeClock(), count_step=1_000_000, time_step=1e9)
    emitter.send(MethodTick("md5", "files", total=1000, done=1))
    emitter.send(MethodTick("md5", "files", total=1000, done=2, end=True))
    assert sink.payloads[-1]["end"] is True
    assert sink.payloads[-1]["done"] == 2


def test_startup_event_done_true_bypasses_throttle():
    sink = FakeSink()
    emitter = ProgressEmitter(sink, FakeClock(), count_step=1_000_000, time_step=1e9)
    emitter.send(StartupTick(files_found=1, bytes_found=10))
    emitter.send(StartupTick(files_found=2, bytes_found=20, done=True))
    assert len(sink.payloads) == 2
    assert sink.payloads[-1]["done"] is True
    assert sink.payloads[-1]["files_found"] == 2


def test_combine_end_bypasses_throttle():
    sink = FakeSink()
    emitter = ProgressEmitter(sink, FakeClock(), count_step=1_000_000, time_step=1e9)
    emitter.send(CombineTick(total=10, done=1))
    emitter.send(CombineTick(total=10, done=10, end=True))
    assert sink.payloads[-1]["end"] is True
    assert sink.payloads[-1]["done"] == 10


def test_heartbeat_due_at_one_second_quiet_not_at_point_nine():
    sink = FakeSink()
    emitter = ProgressEmitter(sink, FakeClock(), heartbeat_s=1.0)
    emitter._open_methods.add("glimpse")
    emitter._streams[("method", "glimpse")] = (0, 0.0)
    assert emitter.send_heartbeats(0.9) == []
    assert emitter.send_heartbeats(1.0) == ["glimpse"]


def test_heartbeat_fills_each_quiet_gap_and_stops_after_end():
    sink = FakeSink()
    emitter = ProgressEmitter(sink, FakeClock(), heartbeat_s=1.0)
    emitter.send(MethodTick("glimpse", "files", total=3, done=0))
    sink.payloads.clear()

    # Three items, 1 s apart: a heartbeat should fill each full-second gap.
    for now in (1.0, 2.0, 3.0):
        emitter.send_heartbeats(now)
    heartbeats = [p for p in sink.payloads if p["event"] == "heartbeat"]
    assert [p["method_id"] for p in heartbeats] == ["glimpse", "glimpse", "glimpse"]

    emitter.send(MethodTick("glimpse", "files", total=3, done=3, end=True))
    sink.payloads.clear()
    assert emitter.send_heartbeats(100.0) == []


def test_no_heartbeat_when_events_arrive_within_the_window():
    sink = FakeSink()
    emitter = ProgressEmitter(sink, FakeClock(), heartbeat_s=1.0, count_step=1, time_step=0.1)
    emitter.send(MethodTick("glimpse", "files", total=10, done=0))
    emitter._streams[("method", "glimpse")] = (0, 0.8)
    assert emitter.send_heartbeats(0.9) == []


def test_heartbeat_window_not_reset_by_a_tick_dropped_by_the_throttle():
    sink = FakeSink()
    emitter = ProgressEmitter(sink, FakeClock(), heartbeat_s=1.0, count_step=1_000_000, time_step=1e9)
    emitter.send(MethodTick("glimpse", "files", total=10, done=0))
    emitter._streams[("method", "glimpse")] = (0, 0.0)
    emitter.send(MethodTick("glimpse", "files", total=10, done=1))  # dropped by the throttle
    assert emitter.send_heartbeats(1.0) == ["glimpse"]


def test_no_heartbeat_before_a_stream_start_event():
    sink = FakeSink()
    emitter = ProgressEmitter(sink, FakeClock(), heartbeat_s=1.0)
    assert emitter.send_heartbeats(100.0) == []


def test_run_end_stops_and_joins_the_heartbeat_thread():
    sink = FakeSink()
    emitter = ProgressEmitter(sink, FakeClock(), heartbeat_s=1.0)
    emitter.send(MethodTick("glimpse", "files", total=1, done=0))
    assert emitter._heartbeat_thread is not None
    emitter.send(RunEndTick(status="ok", succeeded=1, failed=0))
    assert emitter._heartbeat_thread is None


def test_run_id_fixed_per_emitter_distinct_across_emitters():
    sink = FakeSink()
    clock = FakeClock()
    emitter_a = ProgressEmitter(sink, clock)
    emitter_a.send(MethodTick("md5", "files", total=10, done=1))
    emitter_a.send(MethodTick("md5", "files", total=10, done=10))
    emitter_b = ProgressEmitter(sink, clock)
    emitter_b.send(MethodTick("md5", "files", total=10, done=1))
    ids = {p["run_id"] for p in sink.payloads}
    assert sink.payloads[0]["run_id"] == sink.payloads[1]["run_id"]
    assert len(ids) == 2


def test_run_id_env_override(monkeypatch):
    monkeypatch.setenv("CRYSTALIA_PROGRESS_RUN_ID", "viz-run-42")
    sink = FakeSink()
    emitter = ProgressEmitter(sink, FakeClock())
    emitter.send(MethodTick("md5", "files", total=10, done=1))
    assert sink.payloads[0]["run_id"] == "viz-run-42"


def test_socket_sink_delivers_one_payload_per_send():
    with tempfile.TemporaryDirectory() as tmp:
        sock_path = str(Path(tmp) / "progress.sock")
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        listener.bind(sock_path)
        listener.settimeout(1.0)
        try:
            sink = SocketSink(sock_path)
            sink.send({"run_id": "r", "pid": 1, "event": "method", "method_id": "md5", "done": 5})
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
        sink.send({"run_id": "r", "pid": 1, "event": "run_end"})
        sink.send({"run_id": "r", "pid": 1, "event": "run_end"})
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
        assert sink is not None

        listener = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        listener.bind(str(Path(short_dir) / expected_sock_name))
        listener.settimeout(1.0)
        try:
            sink.send({"run_id": "r", "pid": 1, "done": 5})
            data, _ = listener.recvfrom(4096)
            assert json.loads(data)["done"] == 5
        finally:
            listener.close()


def test_resolve_sink_with_no_socket_and_no_json_mode_returns_none(monkeypatch):
    monkeypatch.delenv("CRYSTALIA_PROGRESS_SOCKET", raising=False)
    assert resolve_sink(None) is None
    assert resolve_sink(None, json_mode=False) is None


def test_resolve_sink_json_mode_returns_stdout_sink(monkeypatch):
    monkeypatch.delenv("CRYSTALIA_PROGRESS_SOCKET", raising=False)
    sink = resolve_sink(None, json_mode=True)
    assert isinstance(sink, StdoutSink)


def test_resolve_sink_socket_wins_over_json_mode(monkeypatch):
    monkeypatch.delenv("CRYSTALIA_PROGRESS_SOCKET", raising=False)
    sink = resolve_sink("/tmp/some.sock", json_mode=True)
    assert isinstance(sink, SocketSink)


def test_stdout_sink_writes_one_parseable_json_line(capsys):
    sink = StdoutSink()
    sink.send({"run_id": "r", "pid": 1, "done": 5})
    out = capsys.readouterr().out
    lines = [line for line in out.splitlines() if line]
    assert len(lines) == 1
    payload = json.loads(lines[0])
    assert payload["run_id"] == "r"
    assert payload["done"] == 5
