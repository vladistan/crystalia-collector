"""Throttled machine-readable progress events over a Unix datagram socket or stdout.

A run sends five event types in order: `run_start`, `phase` (startup), `method`
(one stream per method_id), `phase` (combine), `run_end`. Every payload carries
`run_id` and `pid`; `ProgressEmitter` adds those before handing a payload to a
`Sink`.
"""

from __future__ import annotations

import json
import os
import socket
import sys
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import structlog

log = structlog.get_logger()


@dataclass(frozen=True)
class RunStartTick:
    """First event of a run: the methods it will execute and its phase order."""

    methods: list[str]
    phases: list[str]


@dataclass(frozen=True)
class StartupTick:
    """Progress of the one-time source listing; `done` marks the final event."""

    files_found: int
    bytes_found: int
    done: bool = False


@dataclass(frozen=True)
class MethodTick:
    """One point in a method's progress stream. `unit` is `files` or `chunks`."""

    method_id: str
    unit: str
    total: int
    done: int
    end: bool = False


@dataclass(frozen=True)
class CombineTick:
    """One point in the catalog-combine phase stream."""

    total: int
    done: int
    end: bool = False


@dataclass(frozen=True)
class RunEndTick:
    """Last event of a run. `status` is `ok`, `failed` or `cancelled`."""

    status: str
    succeeded: int
    failed: int


@dataclass(frozen=True)
class HeartbeatEvent:
    """A dead-man's-switch event for an open `method` stream quiet for `heartbeat_s`."""

    method_id: str


ProgressTick = RunStartTick | StartupTick | MethodTick | CombineTick | RunEndTick


class Sink(Protocol):
    def send(self, payload: dict[str, object]) -> None: ...


class SocketSink:
    """Fire-and-forget sink over an AF_UNIX SOCK_DGRAM path. Never raises."""

    def __init__(self, path: str) -> None:
        self._path = path
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self._warned = False

    def send(self, payload: dict[str, object]) -> None:
        data = json.dumps(payload).encode()
        try:
            self._sock.sendto(data, self._path)
        except OSError:
            if not self._warned:
                log.warning("progress_send_failed", path=self._path)
                self._warned = True


class StdoutSink:
    """One JSON line per event on stdout, selected by `--progress-json`."""

    def send(self, payload: dict[str, object]) -> None:
        sys.stdout.write(json.dumps(payload) + "\n")
        sys.stdout.flush()


def resolve_sink(cli_path: str | None, json_mode: bool = False) -> Sink | None:
    """CLI path, then `CRYSTALIA_PROGRESS_SOCKET`, then stdout if `json_mode`, else no sink."""
    path = cli_path or os.environ.get("CRYSTALIA_PROGRESS_SOCKET")
    if path:
        return SocketSink(path)
    if json_mode:
        return StdoutSink()
    return None


class ProgressEmitter:
    """Adds `run_id`/`pid` to each tick and throttles per-stream sends to a sink.

    A `method` or `phase` stream emits at most every `count_step` items or
    `time_step` seconds, never before `done` advances `percent_step` of
    `total`. The first tick, an `end` tick and `done == total` always go out.
    One daemon thread sends a `heartbeat` for a quiet `method` stream, from
    its first tick to `run_end`.
    """

    def __init__(
        self,
        sink: Sink,
        clock: Callable[[], float],
        count_step: int = 200,
        time_step: float = 0.25,
        percent_step: float = 0.05,
        heartbeat_s: float = 1.0,
    ) -> None:
        self._sink = sink
        self._clock = clock
        self._count_step = count_step
        self._time_step = time_step
        self._percent_step = percent_step
        self._heartbeat_s = heartbeat_s
        self._run_id = os.environ.get("CRYSTALIA_PROGRESS_RUN_ID") or uuid.uuid4().hex
        self._pid = os.getpid()
        self._streams: dict[tuple[str, str], tuple[int, float]] = {}
        self._lock = threading.RLock()
        self._open_methods: set[str] = set()
        self._heartbeat_thread: threading.Thread | None = None
        self._stop_heartbeat = threading.Event()

    def send(self, tick: ProgressTick) -> None:
        """Dispatch one tick to its event payload, applying that stream's throttle."""
        if isinstance(tick, RunStartTick):
            self._raw({"event": "run_start", "methods": tick.methods, "phases": tick.phases})
        elif isinstance(tick, RunEndTick):
            self._raw({"event": "run_end", "status": tick.status, "succeeded": tick.succeeded, "failed": tick.failed})
            self._stop_heartbeat_thread()
        elif isinstance(tick, StartupTick):
            self._stream(
                ("phase", "startup"),
                force=tick.done,
                payload={
                    "event": "phase",
                    "phase": "startup",
                    "files_found": tick.files_found,
                    "bytes_found": tick.bytes_found,
                    "done": tick.done,
                },
            )
        elif isinstance(tick, MethodTick):
            with self._lock:
                if tick.end:
                    self._open_methods.discard(tick.method_id)
                elif tick.method_id not in self._open_methods:
                    self._open_methods.add(tick.method_id)
                    self._start_heartbeat_thread()
            self._stream(
                ("method", tick.method_id),
                force=tick.end,
                by_count=True,
                total=tick.total,
                done=tick.done,
                payload={
                    "event": "method",
                    "method_id": tick.method_id,
                    "unit": tick.unit,
                    "total": tick.total,
                    "done": tick.done,
                    "end": tick.end,
                },
            )
        elif isinstance(tick, CombineTick):
            self._stream(
                ("phase", "combine"),
                force=tick.end,
                by_count=True,
                total=tick.total,
                done=tick.done,
                payload={
                    "event": "phase",
                    "phase": "combine",
                    "total": tick.total,
                    "done": tick.done,
                    "end": tick.end,
                },
            )

    def _stream(
        self,
        key: tuple[str, str],
        *,
        force: bool,
        payload: dict[str, object],
        by_count: bool = False,
        total: int = 0,
        done: int = 0,
    ) -> None:
        with self._lock:
            now = self._clock()
            last = self._streams.get(key)
            if force or last is None:
                emit = True
            else:
                time_or_count_due = (now - last[1] >= self._time_step) or (
                    by_count and (done - last[0] >= self._count_step or done >= total)
                )
                if by_count and total > 0:
                    percent_floor = max(1, round(total * self._percent_step))
                    percent_due = done - last[0] >= percent_floor
                else:
                    percent_due = True
                emit = time_or_count_due and percent_due
            if emit:
                self._streams[key] = (done, now)
                self._raw(payload)

    def _raw(self, fields: dict[str, object]) -> None:
        with self._lock:
            self._sink.send({"run_id": self._run_id, "pid": self._pid, **fields})

    def _start_heartbeat_thread(self) -> None:
        # Caller holds self._lock (an RLock), so this nested acquire is safe.
        with self._lock:
            if self._heartbeat_thread is None:
                self._stop_heartbeat.clear()
                self._heartbeat_thread = threading.Thread(target=self._heartbeat_loop, daemon=True)
                self._heartbeat_thread.start()

    def _stop_heartbeat_thread(self) -> None:
        self._stop_heartbeat.set()
        thread = self._heartbeat_thread
        if thread is not None:
            thread.join(timeout=max(self._heartbeat_s, 1.0))
            self._heartbeat_thread = None

    def _heartbeat_loop(self) -> None:
        while not self._stop_heartbeat.wait(self._heartbeat_s / 4):
            self.send_heartbeats(self._clock())

    def send_heartbeats(self, now: float) -> list[str]:
        """Send a `heartbeat` for each open `method` stream quiet since `heartbeat_s`.

        Pure with respect to time (driven by `now`, not real sleeping), so a
        test can call it directly without starting the background thread.
        Returns the method ids a heartbeat went out for.
        """
        with self._lock:
            due = [
                method_id
                for method_id in self._open_methods
                if (last := self._streams.get(("method", method_id))) is not None
                and now - last[1] >= self._heartbeat_s
            ]
            for method_id in due:
                prev_done = self._streams[("method", method_id)][0]
                self._streams[("method", method_id)] = (prev_done, now)
                self._raw({"event": "heartbeat", "method_id": method_id})
        return due
