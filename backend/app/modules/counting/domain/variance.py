"""Stock count variance (CNT-03, CNT-04).

Expected quantities are snapshotted when the count starts. Sales, receipts or returns posted after the snapshot
change what should be on the shelf, so they are added to the expected quantity before comparing.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from app.shared.kernel.money import money


@dataclass(frozen=True)
class VarianceLine:
    expected_at_snapshot: Decimal
    movements_since: Decimal
    counted: Decimal
    unit_cost: Decimal

    @property
    def expected_now(self) -> Decimal:
        return self.expected_at_snapshot + self.movements_since

    @property
    def difference(self) -> Decimal:
        return self.counted - self.expected_now

    @property
    def value(self) -> Decimal:
        return money(self.difference * self.unit_cost)
