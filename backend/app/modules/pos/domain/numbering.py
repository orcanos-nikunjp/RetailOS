"""Invoice and credit-note numbers: sequential per store and financial year, never reused (POS-10, SET-06)."""

from __future__ import annotations

import re

from app.shared.kernel.errors import DomainError

PREFIX_RE = re.compile(r"^[A-Z0-9-]{1,12}$")


def validate_prefix(prefix: str) -> None:
    if not PREFIX_RE.match(prefix):
        raise DomainError("Prefix: 1-12 capital letters, digits or dashes", code="INVALID_PREFIX")


def format_number(prefix: str, fy: str, seq: int) -> str:
    """INV/24-25/000123"""
    return f"{prefix}/{fy}/{seq:06d}"
