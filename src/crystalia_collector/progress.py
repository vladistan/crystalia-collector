"""Throttled machine-readable progress ticks over a Unix datagram socket or stdout."""

from __future__ import annotations

import json
import os
import socket
import sys
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Protocol

import structlog

log = structlog.get_logger()


@dataclass(frozen=True)
class ProgressTick:
    """One progress payload: a point-in-time count for one method/item-kind stream."""

    run_id: str
    pid: int
    method_id: str
    item_kind: str
    total: int
    done: int
    end: bool = False


@dataclass(frozen=True)
class WorkTick:
    """A progress count from a scan loop, before the emitter adds run_id and pid."""

    method_id: str
    item_kind: str
    total: int
    done: int
    end: bool = False


class Sink(Protocol):
    def send(self, tick: ProgressTick) -> None: ...


class SocketSink:
    """Fire-and-forget sink over an AF_UNIX SOCK_DGRAM path. Never raises."""

    def __init__(self, path: str) -> None:
        self._path = path
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self._warned = False

    def send(self, tick: ProgressTick) -> None:
        payload = json.dumps(asdict(tick)).encode()
        try:
            self._sock.sendto(payload, self._path)
        except OSError:
            if not self._warned:
                log.warning("progress_send_failed", path=self._path)
                self._warned = True


class StdoutSink:
    """Debug fallback: one JSON line per tick on stdout."""

    def send(self, tick: ProgressTick) -> None:
        sys.stdout.write(json.dumps(asdict(tick)) + "\n")
        sys.stdout.flush()


def resolve_sink(cli_path: str | None) -> Sink:
    """CLI path, then `CRYSTALIA_PROGRESS_SOCKET`, else stdout JSON lines."""
    path = cli_path or os.environ.get("CRYSTALIA_PROGRESS_SOCKET")
    return SocketSink(path) if path else StdoutSink()


class ProgressEmitter:
    """Throttles per-(method_id, item_kind) stream ticks to a sink.

    Emits at most every `count_step` items or `time_step` seconds, always at
    `done == total`, and at `end()` regardless of the throttle.
    """

    def __init__(
        self,
        sink: Sink,
        clock: Callable[[], float],
        count_step: int = 200,
        time_step: float = 0.25,
    ) -> None:
        self._sink = sink
        self._clock = clock
        self._count_step = count_step
        self._time_step = time_step
        self._run_id = os.environ.get("CRYSTALIA_PROGRESS_RUN_ID") or uuid.uuid4().hex
        self._pid = os.getpid()
        self._streams: dict[tuple[str, str], tuple[int, float]] = {}

    def tick(self, method_id: str, item_kind: str, total: int, done: int) -> None:
        key = (method_id, item_kind)
        now = self._clock()
        last = self._streams.get(key)
        emit = last is None or done - last[0] >= self._count_step or now - last[1] >= self._time_step or done >= total
        if emit:
            self._streams[key] = (done, now)
            self._sink.send(
                ProgressTick(self._run_id, self._pid, method_id, item_kind, total, done),
            )

    def end(self, method_id: str, item_kind: str, total: int, done: int) -> None:
        """Send the terminal tick for a stream, bypassing the throttle."""
        self._sink.send(
            ProgressTick(self._run_id, self._pid, method_id, item_kind, total, done, end=True),
        )
