"""GST rate resolution, including price-dependent rates (e.g. garments by value per piece)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from app.shared.kernel.errors import DomainError
from app.shared.kernel.money import taxable_from_inclusive

VALID_GST_RATES = {Decimal(r) for r in ("0", "0.25", "1.5", "3", "5", "12", "18", "28", "40")}


@dataclass(frozen=True)
class TaxSlab:
    max_taxable: Decimal | None  # inclusive upper bound of the taxable value per unit; None = no limit
    rate: Decimal


def parse_slabs(raw: Sequence[Mapping[str, Any]]) -> tuple[TaxSlab, ...]:
    slabs = tuple(
        TaxSlab(
            Decimal(s["max_taxable"]) if s.get("max_taxable") not in (None, "") else None,
            Decimal(str(s["rate"])),
        )
        for s in raw
    )
    for s in slabs:
        validate_rate(s.rate)
    return tuple(sorted(slabs, key=lambda s: (s.max_taxable is None, s.max_taxable or Decimal(0))))


def validate_rate(rate: Decimal) -> None:
    if rate not in VALID_GST_RATES:
        raise DomainError(f"{rate}% is not a GST rate", code="INVALID_GST_RATE")


def resolve_rate(unit_value_inclusive: Decimal, base_rate: Decimal, slabs: Sequence[TaxSlab]) -> Decimal:
    """Pick the slab whose band contains the taxable value per unit.

    The taxable value depends on the rate, so each slab is tested with its own rate.
    """
    if not slabs:
        return base_rate
    for slab in slabs:
        taxable = taxable_from_inclusive(unit_value_inclusive, slab.rate)
        if slab.max_taxable is None or taxable <= slab.max_taxable:
            return slab.rate
    return slabs[-1].rate
