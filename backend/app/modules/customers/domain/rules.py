"""Customer rules: mobile numbers, consent purposes, segment rules, masking."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from app.shared.kernel.errors import DomainError

PURPOSE_INVOICE = "INVOICE_WA"
PURPOSE_PROMO = "PROMO_WA"
PURPOSES = {PURPOSE_INVOICE, PURPOSE_PROMO}
SEGMENT_RULE_KEYS = {
    "min_spend",
    "spend_window_days",
    "bought_department_ids",
    "birthday_this_month",
    "anniversary_this_month",
    "inactive_days",
    "gender",
}


def normalize_mobile(raw: str) -> str:
    """Indian mobile numbers, stored as 91XXXXXXXXXX (E.164 without '+')."""
    digits = re.sub(r"\D", "", raw or "")
    if len(digits) == 10:
        digits = "91" + digits
    elif len(digits) == 11 and digits.startswith("0"):
        digits = "91" + digits[1:]
    if not re.fullmatch(r"91[6-9]\d{9}", digits):
        raise DomainError("Enter a valid 10-digit mobile number", code="INVALID_MOBILE", field="mobile")
    return digits


def mask_mobile(mobile: str | None) -> str | None:
    if not mobile:
        return mobile
    return mobile[:4] + "*" * (len(mobile) - 6) + mobile[-2:]


def validate_segment_rules(rules: Mapping[str, Any]) -> None:
    unknown = set(rules) - SEGMENT_RULE_KEYS
    if unknown:
        raise DomainError(f"Unknown segment rules: {', '.join(sorted(unknown))}", code="INVALID_SEGMENT_RULE")
    if not rules:
        raise DomainError("A segment needs at least one rule", code="INVALID_SEGMENT_RULE")


@dataclass(frozen=True)
class CustomerFacts:
    birthday: date | None
    anniversary: date | None
    gender: str | None
    last_visit_at: datetime | None
    spend_in_window: Decimal = Decimal("0")
    departments_bought: frozenset[str] = field(default_factory=frozenset)


def matches(rules: Mapping[str, Any], facts: CustomerFacts, today: date) -> bool:
    """All rules must hold (AND). Examples: spent over 10,000 in 6 months; bought kids wear; birthday this month."""
    if "min_spend" in rules and facts.spend_in_window < Decimal(str(rules["min_spend"])):
        return False
    if rules.get("bought_department_ids") and not facts.departments_bought & set(
        map(str, rules["bought_department_ids"])
    ):
        return False
    if rules.get("birthday_this_month") and (not facts.birthday or facts.birthday.month != today.month):
        return False
    if rules.get("anniversary_this_month") and (not facts.anniversary or facts.anniversary.month != today.month):
        return False
    if rules.get("gender") and facts.gender != rules["gender"]:
        return False
    if "inactive_days" in rules:
        cutoff = today - timedelta(days=int(rules["inactive_days"]))
        if facts.last_visit_at is not None and facts.last_visit_at.date() > cutoff:
            return False
    return True
