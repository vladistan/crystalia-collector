"""Aggregates the type rows of every row module."""

from __future__ import annotations

from crystalia_data_model.types.registry import TypeEntry
from crystalia_data_model.types.rows import bookend_zip, coverage, inferred, leaves

ROWS: tuple[TypeEntry, ...] = (*leaves.ROWS, *coverage.ROWS, *bookend_zip.ROWS, *inferred.ROWS)

__all__ = ["ROWS"]
