"""Bill calculation (POS-04, POS-05): discounts, offers, GST split, round-off. The one place these rules live.

Prices are tax-inclusive. Order of reductions on each line:
  gross -> manual line discount -> offer discounts -> share of the bill discount -> net (what the customer pays)
GST is backed out of the net per line at the rate for its HSN (or price band), split CGST/SGST within the state
and IGST across states. The grand total is rounded to the nearest rupee.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum

from app.modules.catalogue.domain.tax import TaxSlab, resolve_rate
from app.shared.kernel.errors import DomainError
from app.shared.kernel.money import (
    HUNDRED,
    ZERO,
    allocate,
    money,
    percent_of,
    round_to_rupee,
    taxable_from_inclusive,
)


class DiscountKind(StrEnum):
    PERCENT = "PERCENT"
    AMOUNT = "AMOUNT"


@dataclass(frozen=True)
class Discount:
    kind: DiscountKind
    value: Decimal

    def amount_on(self, base: Decimal) -> Decimal:
        if self.value < 0:
            raise DomainError("Discount can't be negative", code="INVALID_DISCOUNT")
        if self.kind == DiscountKind.PERCENT:
            if self.value > HUNDRED:
                raise DomainError("Discount can't exceed 100%", code="INVALID_DISCOUNT")
            return percent_of(base, self.value)
        if self.value > base:
            raise DomainError("Discount can't exceed the amount", code="INVALID_DISCOUNT")
        return money(self.value)


@dataclass(frozen=True)
class LineInput:
    line_id: uuid.UUID
    qty: Decimal
    unit_price: Decimal
    base_gst_rate: Decimal
    slabs: tuple[TaxSlab, ...] = ()
    manual_discount: Discount | None = None


@dataclass(frozen=True)
class LineCalc:
    line_id: uuid.UUID
    gross: Decimal
    line_discount: Decimal
    offer_discount: Decimal
    bill_discount: Decimal
    net: Decimal
    gst_rate: Decimal
    taxable_value: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal

    @property
    def tax(self) -> Decimal:
        return self.cgst + self.sgst + self.igst


@dataclass(frozen=True)
class TaxRow:
    gst_rate: Decimal
    hsn: str
    taxable_value: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal


@dataclass(frozen=True)
class BillCalc:
    lines: tuple[LineCalc, ...]
    subtotal: Decimal  # sum of gross
    line_discount_total: Decimal
    offer_discount_total: Decimal
    bill_discount_total: Decimal
    taxable_total: Decimal
    tax_total: Decimal
    total_before_round: Decimal
    round_off: Decimal
    grand_total: Decimal
    tax_summary: tuple[TaxRow, ...] = field(default=())

    @property
    def discount_total(self) -> Decimal:
        return self.line_discount_total + self.offer_discount_total + self.bill_discount_total

    def line(self, line_id: uuid.UUID) -> LineCalc:
        return next(ln for ln in self.lines if ln.line_id == line_id)


def manual_line_discount(line: LineInput) -> Decimal:
    gross = money(line.qty * line.unit_price)
    return line.manual_discount.amount_on(gross) if line.manual_discount else ZERO


def calculate(
    lines: Sequence[LineInput],
    offer_discounts: Mapping[uuid.UUID, Decimal],
    bill_discount: Discount | None,
    interstate: bool,
    hsn_by_line: Mapping[uuid.UUID, str] | None = None,
) -> BillCalc:
    if any(ln.qty <= 0 for ln in lines):
        raise DomainError("Quantity must be more than zero", code="INVALID_QUANTITY")
    gross = {ln.line_id: money(ln.qty * ln.unit_price) for ln in lines}
    manual = {ln.line_id: manual_line_discount(ln) for ln in lines}
    after_offers: dict[uuid.UUID, Decimal] = {}
    for ln in lines:
        offer = offer_discounts.get(ln.line_id, ZERO)
        remaining = gross[ln.line_id] - manual[ln.line_id] - offer
        if remaining < 0:
            raise DomainError("Discounts exceed the line amount", code="INVALID_DISCOUNT")
        after_offers[ln.line_id] = remaining
    base = sum(after_offers.values(), ZERO)
    bill_amount = bill_discount.amount_on(base) if bill_discount else ZERO
    shares = dict(zip([ln.line_id for ln in lines], allocate(bill_amount, list(after_offers.values())), strict=True))

    calcs = []
    for ln in lines:
        net = after_offers[ln.line_id] - shares[ln.line_id]
        rate = resolve_rate(net / ln.qty, ln.base_gst_rate, ln.slabs)
        taxable = taxable_from_inclusive(net, rate)
        tax = net - taxable
        if interstate:
            cgst = sgst = ZERO
            igst = tax
        else:
            cgst = money(tax / 2)
            sgst, igst = tax - cgst, ZERO
        calcs.append(
            LineCalc(
                ln.line_id,
                gross[ln.line_id],
                manual[ln.line_id],
                offer_discounts.get(ln.line_id, ZERO),
                shares[ln.line_id],
                net,
                rate,
                taxable,
                cgst,
                sgst,
                igst,
            )
        )

    total = sum((c.net for c in calcs), ZERO)
    grand = round_to_rupee(total)
    return BillCalc(
        lines=tuple(calcs),
        subtotal=sum(gross.values(), ZERO),
        line_discount_total=sum(manual.values(), ZERO),
        offer_discount_total=sum((c.offer_discount for c in calcs), ZERO),
        bill_discount_total=bill_amount,
        taxable_total=sum((c.taxable_value for c in calcs), ZERO),
        tax_total=sum((c.tax for c in calcs), ZERO),
        total_before_round=total,
        round_off=grand - total,
        grand_total=grand,
        tax_summary=summarise_tax(calcs, hsn_by_line or {}),
    )


def summarise_tax(calcs: Sequence[LineCalc], hsn_by_line: Mapping[uuid.UUID, str]) -> tuple[TaxRow, ...]:
    """GST split per HSN and rate, as printed on the invoice."""
    rows: dict[tuple[str, Decimal], list[Decimal]] = {}
    for c in calcs:
        key = (hsn_by_line.get(c.line_id, ""), c.gst_rate)
        acc = rows.setdefault(key, [ZERO, ZERO, ZERO, ZERO])
        acc[0] += c.taxable_value
        acc[1] += c.cgst
        acc[2] += c.sgst
        acc[3] += c.igst
    return tuple(
        TaxRow(rate, hsn, *vals) for (hsn, rate), vals in sorted(rows.items(), key=lambda kv: (kv[0][1], kv[0][0]))
    )


def exceeds_limit(base: Decimal, discount: Decimal, max_pct: Decimal) -> bool:
    """A manual discount beyond the role's limit needs override permission or an admin PIN (POS-04, USR-03)."""
    if discount <= 0 or base <= 0:
        return False
    return discount * HUNDRED / base > max_pct


@dataclass(frozen=True)
class PaymentInput:
    mode: str
    amount: Decimal
    reference: str | None = None
    tendered: Decimal | None = None


PAYMENT_MODES = {"CASH", "UPI", "CARD", "STORE_CREDIT", "CREDIT_NOTE"}


def validate_payments(payments: Sequence[PaymentInput], grand_total: Decimal) -> Decimal:
    """Split payments must add up to the grand total exactly. Returns the cash change to give back."""
    if not payments:
        raise DomainError("Add a payment", code="PAYMENT_REQUIRED")
    change = ZERO
    for p in payments:
        if p.mode not in PAYMENT_MODES:
            raise DomainError(f"Unknown payment mode {p.mode}", code="INVALID_PAYMENT_MODE")
        if p.amount <= 0:
            raise DomainError("Payment amount must be more than zero", code="INVALID_PAYMENT")
        if p.tendered is not None:
            if p.mode != "CASH":
                raise DomainError("Only cash can be tendered", code="INVALID_PAYMENT")
            if p.tendered < p.amount:
                raise DomainError("Cash tendered is less than the amount", code="INVALID_PAYMENT")
            change += p.tendered - p.amount
        if p.mode in ("UPI", "CARD") and not p.reference:
            raise DomainError(f"Enter the {p.mode} reference number", code="PAYMENT_REFERENCE_REQUIRED")
    paid = sum((p.amount for p in payments), ZERO)
    if money(paid) != money(grand_total):
        raise DomainError(
            f"Payments ({paid}) must equal the bill total ({grand_total})",
            code="PAYMENT_MISMATCH",
            paid=f"{paid:.2f}",
            total=f"{grand_total:.2f}",
        )
    return money(change)


def prorate(amount: Decimal, part_qty: Decimal, full_qty: Decimal) -> Decimal:
    """Share of a snapshotted line value for a partial return."""
    return money(amount * part_qty / full_qty)
