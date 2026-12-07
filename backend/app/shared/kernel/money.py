"""Money and quantity rules. Every rounding decision in RetailOS lives here (NFR-16)."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal

PAISA = Decimal("0.01")
RUPEE = Decimal("1")
MILLI = Decimal("0.001")
ZERO = Decimal("0")
HUNDRED = Decimal("100")


def money(value: Decimal | int | str) -> Decimal:
    """Round to paise, half-up. Floats are rejected so they can never leak into money maths."""
    if isinstance(value, float):
        raise TypeError("float is not allowed for money")
    return Decimal(value).quantize(PAISA, rounding=ROUND_HALF_UP)


def qty(value: Decimal | int | str) -> Decimal:
    if isinstance(value, float):
        raise TypeError("float is not allowed for quantities")
    return Decimal(value).quantize(MILLI, rounding=ROUND_HALF_UP)


def round_to_rupee(value: Decimal) -> Decimal:
    """Invoice grand total is rounded to the nearest rupee, half-up."""
    return value.quantize(RUPEE, rounding=ROUND_HALF_UP).quantize(PAISA)


def percent_of(amount: Decimal, pct: Decimal) -> Decimal:
    return money(amount * pct / HUNDRED)


def taxable_from_inclusive(gross: Decimal, rate_pct: Decimal) -> Decimal:
    """Back out the taxable value from a tax-inclusive amount."""
    return money(gross * HUNDRED / (HUNDRED + rate_pct))


def allocate(total: Decimal, weights: Sequence[Decimal]) -> list[Decimal]:
    """Split `total` pro-rata to `weights` in paise; the last non-zero weight absorbs the remainder."""
    total = money(total)
    weight_sum = sum(weights, ZERO)
    if not weights:
        return []
    if weight_sum == ZERO:
        return [ZERO.quantize(PAISA)] * len(weights)
    shares = [money(total * w / weight_sum) for w in weights]
    last = max(i for i, w in enumerate(weights) if w != ZERO)
    shares[last] += total - sum(shares, ZERO)
    return shares


def format_inr(value: Decimal) -> str:
    """Indian digit grouping, e.g. 123456.5 -> '1,23,456.50'."""
    value = money(value)
    sign = "-" if value < 0 else ""
    whole, frac = f"{abs(value):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups: list[str] = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join([*groups, tail])
    return f"{sign}{whole}.{frac}"
