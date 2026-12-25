"""Body of the `push` command: JSON lines on stdout, human text on stderr."""

from __future__ import annotations

import dataclasses
import json
import os
import signal
import sys
import threading
import time
import traceback
from collections.abc import Callable
from pathlib import Path
from types import FrameType
from typing import TextIO

import sentry_sdk
import structlog

from crystalia_collector.store.config import PROFILE_ENV, load_profile
from crystalia_collector.store.errors import PushError, StoreError
from crystalia_collector.store.push import PushCancelled, PushResult, push

PROGRESS_SECONDS = 0.25
ALWAYS_SHOWN = ("sending", "deleting")


def emit(out: TextIO, **fields: object) -> None:
    """Write one JSON object as one flushed line."""
    out.write(json.dumps(fields) + "\n")
    out.flush()


class ProgressWriter:
    """Progress callback: one line per batch step, scan lines at most every PROGRESS_SECONDS."""

    def __init__(self, out: TextIO) -> None:
        self._out = out
        self._last = float("-inf")
        self._shown: tuple[str, int, int] | None = None

    def __call__(self, phase: str, done: int, total: int) -> None:
        now = time.monotonic()
        if (phase, done, total) == self._shown:
            return
        if phase in ALWAYS_SHOWN or done >= total or now - self._last >= PROGRESS_SECONDS:
            self._last = now
            self._shown = (phase, done, total)
            emit(self._out, type="progress", phase=phase, done=done, total=total)


def cancel_handler(flag: threading.Event) -> Callable[[int, FrameType | None], None]:
    """Signal handler that only sets `flag`; repeated signals change nothing more."""

    def handle(number: int, frame: FrameType | None) -> None:
        flag.set()

    return handle


def _fail(out: TextIO, err: TextIO, kind: str, message: str, code: str) -> str:
    emit(out, type="error", kind=kind, message=message)
    err.write(message + "\n")
    err.flush()
    return code


def run_push(ttl: Path, profile_name: str, config: Path | None, out: TextIO, err: TextIO) -> str:
    """Push `ttl`; return the name of the matching ExitCode member."""
    saved_logging = structlog.get_config()
    structlog.configure(logger_factory=structlog.PrintLoggerFactory(file=sys.stderr))
    try:
        return _run(ttl, profile_name, config, out, err)
    finally:
        structlog.configure(**saved_logging)


def _run(ttl: Path, profile_name: str, config: Path | None, out: TextIO, err: TextIO) -> str:
    path = ttl.resolve()
    profile = load_profile(config, {**os.environ, PROFILE_ENV: profile_name})
    if isinstance(profile, StoreError):
        return _fail(out, err, "config", f"{path}: {profile.message}", "CONFIG")
    flag = threading.Event()
    handler = cancel_handler(flag)
    saved = {number: signal.signal(number, handler) for number in (signal.SIGTERM, signal.SIGINT)}
    try:
        outcome = push(path, profile, ProgressWriter(out), cancel=flag.is_set)
    except Exception as exc:  # any crash still ends in one error line
        err.write(traceback.format_exc())
        sentry_sdk.capture_exception(exc)
        return _fail(out, err, "failed", f"{path}: {type(exc).__name__}: {exc}", "PUSH_FAILED")
    finally:
        for number, previous in saved.items():
            signal.signal(number, previous)
    return _report(outcome, out, err)


def _report(outcome: PushResult | PushError | PushCancelled, out: TextIO, err: TextIO) -> str:
    if isinstance(outcome, PushResult):
        emit(out, type="result", **dataclasses.asdict(outcome))
        return "OK"
    if isinstance(outcome, PushCancelled):
        emit(out, type="cancelled", triples_sent=outcome.triples_sent, triples_deleted=outcome.triples_deleted)
        err.write(
            f"{outcome.path}: stopped; deleted {outcome.triples_deleted} of {outcome.triples_sent} sent triples\n"
        )
        err.flush()
        return "CANCELLED"
    code = {"refused": "REFUSED", "config": "CONFIG"}.get(outcome.kind, "PUSH_FAILED")
    return _fail(out, err, outcome.kind, outcome.message, code)
