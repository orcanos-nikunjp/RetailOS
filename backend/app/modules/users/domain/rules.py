"""User and role rules, free of framework code."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from app.shared.kernel.errors import DomainError

PIN_RE = re.compile(r"^\d{4,6}$")
USERNAME_RE = re.compile(r"^[a-z0-9._-]{3,60}$")
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")


def validate_password(password: str) -> None:
    if len(password) < 8 or not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        raise DomainError(
            "Password must be at least 8 characters and contain a letter and a digit",
            code="WEAK_PASSWORD",
        )


def validate_email(email: str) -> None:
    if len(email) > 254 or not EMAIL_RE.match(email):
        raise DomainError("Enter a valid email address", code="INVALID_EMAIL")


def validate_pin(pin: str) -> None:
    if not PIN_RE.match(pin):
        raise DomainError("PIN must be 4 to 6 digits", code="INVALID_PIN")


def validate_username(username: str) -> None:
    if not USERNAME_RE.match(username):
        raise DomainError(
            "Username: 3-60 characters, lowercase letters, digits, dot, dash or underscore",
            code="INVALID_USERNAME",
        )


@dataclass(frozen=True)
class RoleLimits:
    max_discount_pct: Decimal = Decimal("0")
    can_cancel_bills: bool = False
    can_see_cost: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RoleLimits:
        pct = Decimal(str(data.get("max_discount_pct", "0")))
        if not Decimal("0") <= pct <= Decimal("100"):
            raise DomainError("Maximum discount must be between 0 and 100", code="INVALID_LIMIT")
        return cls(pct, bool(data.get("can_cancel_bills", False)), bool(data.get("can_see_cost", False)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_discount_pct": str(self.max_discount_pct),
            "can_cancel_bills": self.can_cancel_bills,
            "can_see_cost": self.can_see_cost,
        }
