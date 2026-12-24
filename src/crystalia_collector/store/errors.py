"""Error value returned by store calls."""

from __future__ import annotations

from dataclasses import dataclass

KINDS = ("config", "auth", "unreachable", "timeout", "http", "rejected", "refused")


@dataclass(frozen=True)
class StoreError:
    """A failed store call, returned as a value; `kind` is one of KINDS."""

    kind: str
    query_kind: str
    endpoint: str
    status: int | None
    message: str
    engine_reply: str
