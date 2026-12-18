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
    `total` (caps a long, slow stream near `1 / percent_step` events). The
    first tick of a stream, an `end` tick and `done == total` always go out.
    """

    def __init__(
        self,
        sink: Sink,
        clock: Callable[[], float],
        count_step: int = 200,
        time_step: float = 0.25,
        percent_step: float = 0.05,
    ) -> None:
        self._sink = sink
        self._clock = clock
        self._count_step = count_step
        self._time_step = time_step
        self._percent_step = percent_step
        self._run_id = os.environ.get("CRYSTALIA_PROGRESS_RUN_ID") or uuid.uuid4().hex
        self._pid = os.getpid()
        self._streams: dict[tuple[str, str], tuple[int, float]] = {}

    def send(self, tick: ProgressTick) -> None:
        """Dispatch one tick to its event payload, applying that stream's throttle."""
        if isinstance(tick, RunStartTick):
            self._raw({"event": "run_start", "methods": tick.methods, "phases": tick.phases})
        elif isinstance(tick, RunEndTick):
            self._raw({"event": "run_end", "status": tick.status, "succeeded": tick.succeeded, "failed": tick.failed})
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
        self._sink.send({"run_id": self._run_id, "pid": self._pid, **fields})
