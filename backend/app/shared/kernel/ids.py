"""Identifiers and time. UUIDv7 keeps ids time-ordered, which makes cursor pagination by id stable."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime


def new_id() -> uuid.UUID:
    return uuid.uuid7()


_now: Callable[[], datetime] = lambda: datetime.now(UTC)  # noqa: E731


def utcnow() -> datetime:
    return _now()


def set_clock(fn: Callable[[], datetime] | None) -> None:
    """Test hook: freeze or move time. Pass None to restore the real clock."""
    global _now
    _now = fn or (lambda: datetime.now(UTC))


def financial_year(day: date, start_month: int = 4) -> str:
    """Indian financial year label, April to March: 2026-12-06 -> '26-27'."""
    start = day.year if day.month >= start_month else day.year - 1
    return f"{start % 100:02d}-{(start + 1) % 100:02d}"
