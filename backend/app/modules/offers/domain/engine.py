"""Offer engine (OFF-01..07): pure functions, no I/O.

Stacking rule (OFF-05), applied greedily so the customer gets the best saving:
1. Every eligible offer is evaluated on the current cart.
2. The offer with the largest saving is applied (ties: lower priority number first).
3. A non-stackable offer only applies to lines that carry no other offer, and locks the lines it touches.
   A stackable offer can share lines with other stackable offers, applied on the already-reduced amount.
4. Repeat until no offer adds a saving. Bill-level offers touch every line.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from app.shared.kernel.errors import DomainError
from app.shared.kernel.money import ZERO, allocate, money, percent_of


class OfferType(StrEnum):
    PERCENT = "PERCENT"  # % off items in scope
    FLAT = "FLAT"  # amount off per unit in scope
    BUY_X_GET_Y = "BUY_X_GET_Y"  # buy X, get Y cheapest free or % off
    BUY_N_FOR_PRICE = "BUY_N_FOR_PRICE"  # any N in scope for a fixed price
    SPEND_X_GET_Y = "SPEND_X_GET_Y"  # bill reaches X -> amount or % off the bill
    FREE_GIFT = "FREE_GIFT"  # bill reaches X -> gift item added at zero price


BILL_LEVEL = {OfferType.SPEND_X_GET_Y, OfferType.FREE_GIFT}
SCOPE_KINDS = {"all", "department", "category", "brand", "items", "segment"}


@dataclass(frozen=True)
class Scope:
    kind: str = "all"
    ids: frozenset[str] = field(default_factory=frozenset)  # category/department/variant/product ids or brands

    def covers(self, line: CartItem) -> bool:
        match self.kind:
            case "all" | "segment":
                return True
            case "department":
                return str(line.department_id) in self.ids
            case "category":
                return any(str(c) in self.ids for c in line.category_path)
            case "brand":
                return (line.brand or "").lower() in {b.lower() for b in self.ids}
            case "items":
                return str(line.variant_id) in self.ids or str(line.product_id) in self.ids
        return False


@dataclass(frozen=True)
class Validity:
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    days_of_week: frozenset[int] = frozenset()  # 0=Monday; empty = every day
    min_bill_value: Decimal = ZERO
    max_uses_per_customer: int | None = None

    def active_at(self, now: datetime) -> bool:
        if self.starts_at and now < self.starts_at:
            return False
        if self.ends_at and now > self.ends_at:
            return False
        return not self.days_of_week or now.weekday() in self.days_of_week


@dataclass(frozen=True)
class Offer:
    id: uuid.UUID
    name: str
    type: OfferType
    params: Mapping[str, Any]
    scope: Scope = Scope()
    validity: Validity = Validity()
    priority: int = 100
    stackable: bool = False
    requires_coupon: bool = False
    segment_ids: frozenset[uuid.UUID] = frozenset()

    def dec(self, key: str, default: str = "0") -> Decimal:
        return Decimal(str(self.params.get(key, default)))


@dataclass(frozen=True)
class CartItem:
    line_id: uuid.UUID
    variant_id: uuid.UUID
    product_id: uuid.UUID
    department_id: uuid.UUID
    category_path: tuple[uuid.UUID, ...]
    brand: str | None
    qty: Decimal
    unit_price: Decimal  # tax-inclusive
    manual_discount: Decimal = ZERO  # line discount typed by the cashier, applied before offers

    @property
    def gross(self) -> Decimal:
        return money(self.qty * self.unit_price)


@dataclass(frozen=True)
class EvalContext:
    now: datetime
    customer_segment_ids: frozenset[uuid.UUID] = frozenset()
    coupon_offer_ids: frozenset[uuid.UUID] = frozenset()
    uses_by_customer: Mapping[uuid.UUID, int] = field(default_factory=dict)


@dataclass(frozen=True)
class AppliedOffer:
    offer_id: uuid.UUID
    name: str
    amount: Decimal
    per_line: Mapping[uuid.UUID, Decimal]
    gift_variant_id: uuid.UUID | None = None


@dataclass(frozen=True)
class OfferResult:
    applied: tuple[AppliedOffer, ...]

    def line_discount(self, line_id: uuid.UUID) -> Decimal:
        return sum((a.per_line.get(line_id, ZERO) for a in self.applied), ZERO)

    def line_offer_ids(self, line_id: uuid.UUID) -> list[uuid.UUID]:
        return [a.offer_id for a in self.applied if a.per_line.get(line_id, ZERO) > 0]

    @property
    def total(self) -> Decimal:
        return sum((a.amount for a in self.applied), ZERO)

    @property
    def gifts(self) -> list[tuple[uuid.UUID, uuid.UUID]]:
        return [(a.offer_id, a.gift_variant_id) for a in self.applied if a.gift_variant_id]


def validate_offer(offer: Offer) -> None:
    p = offer.dec
    if offer.scope.kind not in SCOPE_KINDS:
        raise DomainError("Unknown offer scope", code="INVALID_OFFER")
    match offer.type:
        case OfferType.PERCENT:
            if not ZERO < p("percent") <= 100:
                raise DomainError("Percent must be between 0 and 100", code="INVALID_OFFER")
        case OfferType.FLAT:
            if p("amount") <= 0:
                raise DomainError("Amount must be more than zero", code="INVALID_OFFER")
        case OfferType.BUY_X_GET_Y:
            if p("buy_qty") < 1 or p("get_qty") < 1 or not ZERO < p("get_percent", "100") <= 100:
                raise DomainError("Buy and get quantities must be at least 1", code="INVALID_OFFER")
        case OfferType.BUY_N_FOR_PRICE:
            if p("bundle_qty") < 2 or p("bundle_price") <= 0:
                raise DomainError("Bundle needs at least 2 items and a price", code="INVALID_OFFER")
        case OfferType.SPEND_X_GET_Y:
            if p("min_spend") <= 0 or (p("amount") <= 0 and p("percent") <= 0):
                raise DomainError("Set the spend threshold and an amount or percent off", code="INVALID_OFFER")
        case OfferType.FREE_GIFT:
            if p("min_spend") <= 0 or not offer.params.get("gift_variant_id"):
                raise DomainError("Set the spend threshold and the gift item", code="INVALID_OFFER")


def _eligible(offer: Offer, ctx: EvalContext, subtotal: Decimal) -> bool:
    if not offer.validity.active_at(ctx.now):
        return False
    if subtotal < offer.validity.min_bill_value:
        return False
    if offer.requires_coupon and offer.id not in ctx.coupon_offer_ids:
        return False
    if offer.segment_ids and not offer.segment_ids & ctx.customer_segment_ids:
        return False
    limit = offer.validity.max_uses_per_customer
    return not (limit is not None and ctx.uses_by_customer.get(offer.id, 0) >= limit)


def _units(lines: Sequence[CartItem], net: Mapping[uuid.UUID, Decimal]) -> list[tuple[uuid.UUID, Decimal]]:
    """Expand whole units with their current net unit price, most expensive first."""
    units: list[tuple[uuid.UUID, Decimal]] = []
    for line in lines:
        whole = int(line.qty)
        if whole <= 0:
            continue
        unit_net = net[line.line_id] / line.qty
        units += [(line.line_id, unit_net)] * whole
    return sorted(units, key=lambda u: u[1], reverse=True)


def _sum_units(units: Sequence[tuple[uuid.UUID, Decimal]]) -> dict[uuid.UUID, Decimal]:
    out: dict[uuid.UUID, Decimal] = {}
    for line_id, amount in units:
        out[line_id] = out.get(line_id, ZERO) + amount
    return {k: money(v) for k, v in out.items()}


def _saving(offer: Offer, lines: Sequence[CartItem], net: Mapping[uuid.UUID, Decimal]) -> dict[uuid.UUID, Decimal]:
    """Per-line saving of one offer on the given lines at their current net amounts."""
    p = offer.dec
    match offer.type:
        case OfferType.PERCENT:
            return {ln.line_id: percent_of(net[ln.line_id], p("percent")) for ln in lines}
        case OfferType.FLAT:
            return {ln.line_id: min(money(p("amount") * ln.qty), net[ln.line_id]) for ln in lines}
        case OfferType.BUY_X_GET_Y:
            group = int(p("buy_qty") + p("get_qty"))
            units = _units(lines, net)
            discounted = []
            for start in range(0, len(units) - group + 1, group):
                block = units[start : start + group]
                discounted += [
                    (lid, price * p("get_percent", "100") / 100) for lid, price in block[-int(p("get_qty")) :]
                ]
            return _sum_units(discounted)
        case OfferType.BUY_N_FOR_PRICE:
            n = int(p("bundle_qty"))
            units = _units(lines, net)
            out: list[tuple[uuid.UUID, Decimal]] = []
            for start in range(0, len(units) - n + 1, n):
                block = units[start : start + n]
                block_total = sum((u[1] for u in block), ZERO)
                save = block_total - p("bundle_price")
                if save <= 0:
                    break
                shares = allocate(save, [u[1] for u in block])
                out += [(lid, s) for (lid, _), s in zip(block, shares, strict=True)]
            return _sum_units(out)
        case OfferType.SPEND_X_GET_Y:
            total = sum((net[ln.line_id] for ln in lines), ZERO)
            if total < p("min_spend"):
                return {}
            off = min(money(p("amount")) if p("amount") > 0 else percent_of(total, p("percent")), total)
            shares = allocate(off, [net[ln.line_id] for ln in lines])
            return {ln.line_id: s for ln, s in zip(lines, shares, strict=True)}
    return {}


def evaluate(offers: Sequence[Offer], cart: Sequence[CartItem], ctx: EvalContext) -> OfferResult:
    net: dict[uuid.UUID, Decimal] = {ln.line_id: max(ln.gross - ln.manual_discount, ZERO) for ln in cart}
    subtotal = sum(net.values(), ZERO)
    candidates = sorted((o for o in offers if _eligible(o, ctx, subtotal)), key=lambda o: (o.priority, o.name))
    locked: set[uuid.UUID] = set()
    discounted: set[uuid.UUID] = set()
    applied: list[AppliedOffer] = []
    remaining = list(candidates)

    while remaining:
        best: tuple[Decimal, Offer, dict[uuid.UUID, Decimal]] | None = None
        for offer in remaining:
            if offer.type == OfferType.FREE_GIFT:
                continue
            scope_lines = [ln for ln in cart if offer.scope.covers(ln)] if offer.type not in BILL_LEVEL else list(cart)
            usable = [
                ln
                for ln in scope_lines
                if ln.line_id not in locked and (offer.stackable or ln.line_id not in discounted)
            ]
            if offer.type in BILL_LEVEL and len(usable) != len(scope_lines):
                continue  # a bill-level offer needs every line free of exclusive offers
            per_line = {k: v for k, v in _saving(offer, usable, net).items() if v > 0}
            amount = sum(per_line.values(), ZERO)
            if amount > 0 and (best is None or amount > best[0]):
                best = (amount, offer, per_line)
        if best is None:
            break
        amount, offer, per_line = best
        for line_id, value in per_line.items():
            net[line_id] -= value
            discounted.add(line_id)
            if not offer.stackable:
                locked.add(line_id)
        applied.append(AppliedOffer(offer.id, offer.name, amount, per_line))
        remaining.remove(offer)

    final_total = sum(net.values(), ZERO)
    for offer in remaining:
        if offer.type == OfferType.FREE_GIFT and final_total >= offer.dec("min_spend"):
            applied.append(
                AppliedOffer(offer.id, offer.name, ZERO, {}, uuid.UUID(str(offer.params["gift_variant_id"])))
            )
    return OfferResult(tuple(applied))
