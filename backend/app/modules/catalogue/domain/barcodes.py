"""Barcode value rules: Code 128 (own codes) and EAN-13 (manufacturer codes)."""

from __future__ import annotations

from app.shared.kernel.errors import DomainError

CODE128 = "CODE128"
EAN13 = "EAN13"


def ean13_check_digit(first12: str) -> int:
    total = sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(first12))
    return (10 - total % 10) % 10


def validate_barcode(value: str, kind: str) -> str:
    value = value.strip()
    if kind == EAN13:
        if len(value) != 13 or not value.isdigit() or ean13_check_digit(value[:12]) != int(value[12]):
            raise DomainError("EAN-13 barcode must be 13 digits with a valid check digit", code="INVALID_BARCODE")
        return value
    if kind == CODE128:
        if not 1 <= len(value) <= 48 or not all(32 <= ord(c) < 127 for c in value):
            raise DomainError("Code 128 barcode must be 1-48 printable ASCII characters", code="INVALID_BARCODE")
        return value
    raise DomainError(f"Unsupported barcode type {kind}", code="INVALID_BARCODE")


def guess_type(value: str) -> str:
    if len(value) == 13 and value.isdigit() and ean13_check_digit(value[:12]) == int(value[12]):
        return EAN13
    return CODE128
