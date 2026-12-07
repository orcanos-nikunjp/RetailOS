"""Stock ledger rules: movement types, reason codes and the on-hand invariant."""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal
from enum import StrEnum

from app.shared.kernel.errors import DomainError


class MovementType(StrEnum):
    RECEIPT = "RECEIPT"
    SALE = "SALE"
    RETURN = "RETURN"
    ADJUST = "ADJUST"
    TRANSFER = "TRANSFER"
    COUNT = "COUNT"


class AdjustReason(StrEnum):
    DAMAGE = "DAMAGE"
    LOSS = "LOSS"
    FOUND = "FOUND"
    SAMPLE = "SAMPLE"
    CORRECTION = "CORRECTION"


INCREASING = {AdjustReason.FOUND}
DECREASING = {AdjustReason.DAMAGE, AdjustReason.LOSS, AdjustReason.SAMPLE}


def signed_adjustment(reason: AdjustReason, qty: Decimal) -> Decimal:
    """Damage, loss and samples reduce stock; found increases; corrections carry their own sign."""
    if qty == 0:
        raise DomainError("Quantity can't be zero", code="INVALID_QUANTITY")
    if reason in DECREASING:
        return -abs(qty)
    if reason in INCREASING:
        return abs(qty)
    return qty


def ensure_available(on_hand: Decimal, change: Decimal, allow_negative: bool, item_code: str) -> None:
    if change < 0 and on_hand + change < 0 and not allow_negative:
        raise DomainError(
            f"Not enough stock for {item_code}: {on_hand.normalize():f} on hand",
            code="INSUFFICIENT_STOCK",
            itemCode=item_code,
            onHand=f"{on_hand.normalize():f}",
        )


def on_hand_from(movements: Iterable[Decimal]) -> Decimal:
    return sum(movements, Decimal("0"))
