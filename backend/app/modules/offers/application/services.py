"""Offer use cases: manage offers, bulk coupons, evaluate carts, record redemptions (OFF-01..07)."""

from __future__ import annotations

import secrets
import string
import uuid
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.modules.offers.domain.engine import (
    CartItem,
    EvalContext,
    Offer,
    OfferResult,
    OfferType,
    Scope,
    Validity,
    evaluate,
    validate_offer,
)
from app.modules.offers.infrastructure.models import Coupon, OfferRedemption, OfferRow
from app.modules.users.application import audit
from app.shared.kernel.actor import Actor
from app.shared.kernel.errors import DomainError, NotFound
from app.shared.kernel.ids import utcnow

OFFER_FIELDS = [
    "name",
    "type",
    "rules",
    "scope",
    "starts_at",
    "ends_at",
    "days_of_week",
    "min_bill_value",
    "max_uses_per_customer",
    "priority",
    "stackable",
    "requires_coupon",
    "is_season_sale",
    "is_active",
]
COUPON_ALPHABET = string.ascii_uppercase.replace("O", "").replace("I", "") + "23456789"


def to_domain(row: OfferRow) -> Offer:
    scope = row.scope or {}
    kind = scope.get("kind", "all")
    return Offer(
        id=row.id,
        name=row.name,
        type=OfferType(row.type),
        params=row.rules or {},
        scope=Scope(kind, frozenset(str(i) for i in scope.get("ids", []))),
        validity=Validity(
            row.starts_at,
            row.ends_at,
            frozenset(int(d) for d in row.days_of_week or []),
            Decimal(row.min_bill_value or 0),
            row.max_uses_per_customer,
        ),
        priority=row.priority,
        stackable=row.stackable,
        requires_coupon=row.requires_coupon,
        segment_ids=frozenset(uuid.UUID(str(i)) for i in scope.get("ids", [])) if kind == "segment" else frozenset(),
    )


def _apply_fields(row: OfferRow, data: dict[str, Any]) -> None:
    for f in OFFER_FIELDS:
        if f in data:
            setattr(row, f, data[f])
    if row.is_season_sale and row.type not in (OfferType.PERCENT, OfferType.FLAT):
        raise DomainError("A season sale is a percent or flat markdown", code="INVALID_OFFER")
    if row.is_season_sale and not (row.starts_at and row.ends_at):
        raise DomainError("A season sale needs a start and end date", code="INVALID_OFFER")
    if row.starts_at and row.ends_at and row.ends_at <= row.starts_at:
        raise DomainError("End must be after start", code="INVALID_OFFER")
    try:
        OfferType(row.type)
    except ValueError as exc:
        raise DomainError("Unknown offer type", code="INVALID_OFFER") from exc
    validate_offer(to_domain(row))


def create_offer(session: Session, actor: Actor, data: dict[str, Any]) -> OfferRow:
    row = OfferRow(created_by=actor.user_id)
    _apply_fields(row, data)
    session.add(row)
    session.flush()
    audit.record(session, actor, "create", "offer", row.id, after=audit.snapshot(row, OFFER_FIELDS))
    return row


def get_offer(session: Session, offer_id: uuid.UUID) -> OfferRow:
    row = session.get(OfferRow, offer_id)
    if row is None:
        raise NotFound("Offer not found", code="OFFER_NOT_FOUND")
    return row


def update_offer(session: Session, actor: Actor, row: OfferRow, data: dict[str, Any]) -> OfferRow:
    before = audit.snapshot(row, OFFER_FIELDS)
    _apply_fields(row, data)
    row.updated_by = actor.user_id
    session.flush()
    audit.record(session, actor, "update", "offer", row.id, before=before, after=audit.snapshot(row, OFFER_FIELDS))
    return row


def list_offers(session: Session, active_only: bool = False) -> list[OfferRow]:
    stmt = select(OfferRow).order_by(OfferRow.priority, OfferRow.name)
    if active_only:
        stmt = stmt.where(OfferRow.is_active.is_(True))
    return list(session.scalars(stmt))


def generate_coupons(
    session: Session,
    actor: Actor,
    offer_id: uuid.UUID,
    count: int,
    prefix: str,
    max_uses: int | None,
    campaign_id: uuid.UUID | None = None,
) -> list[Coupon]:
    offer = get_offer(session, offer_id)
    if not 1 <= count <= 5000:
        raise DomainError("Generate between 1 and 5000 coupons at a time", code="INVALID_COUPON_COUNT")
    prefix = "".join(ch for ch in prefix.upper() if ch.isalnum())[:10]
    coupons: list[Coupon] = []
    existing = set(session.scalars(select(Coupon.code).where(Coupon.code.like(f"{prefix}%"))))
    while len(coupons) < count:
        code = prefix + "".join(secrets.choice(COUPON_ALPHABET) for _ in range(8))
        if code in existing:
            continue
        existing.add(code)
        coupons.append(
            Coupon(
                offer_id=offer.id,
                code=code,
                max_uses=max_uses,
                campaign_id=campaign_id,
                created_by=actor.user_id,
            )
        )
    session.add_all(coupons)
    session.flush()
    audit.record(session, actor, "generate_coupons", "offer", offer.id, after={"count": count, "prefix": prefix})
    return coupons


def resolve_coupon(session: Session, code: str) -> Coupon:
    coupon = session.scalar(select(Coupon).where(func.upper(Coupon.code) == code.strip().upper()))
    if coupon is None or not coupon.is_active:
        raise DomainError("Coupon code is not valid", code="COUPON_INVALID")
    if coupon.max_uses is not None and coupon.used_count >= coupon.max_uses:
        raise DomainError("Coupon has already been used", code="COUPON_USED")
    offer = get_offer(session, coupon.offer_id)
    if not offer.is_active or not to_domain(offer).validity.active_at(utcnow()):
        raise DomainError("Coupon offer is not active now", code="COUPON_EXPIRED")
    return coupon


def evaluate_cart(
    session: Session,
    cart: Sequence[CartItem],
    customer_id: uuid.UUID | None,
    coupon_codes: Sequence[str] = (),
) -> OfferResult:
    from app.modules.customers.application.services import segment_ids_for

    coupons = [resolve_coupon(session, c) for c in coupon_codes]
    segments = frozenset(segment_ids_for(session, customer_id)) if customer_id else frozenset()
    uses: dict[uuid.UUID, int] = {}
    if customer_id:
        uses = {
            oid: int(n)
            for oid, n in session.execute(
                select(OfferRedemption.offer_id, func.count())
                .where(OfferRedemption.customer_id == customer_id, OfferRedemption.reversed.is_(False))
                .group_by(OfferRedemption.offer_id)
            )
        }
    ctx = EvalContext(utcnow(), segments, frozenset(c.offer_id for c in coupons), uses)
    offers = [to_domain(r) for r in list_offers(session, active_only=True)]
    return evaluate(offers, cart, ctx)


def record_redemptions(
    session: Session,
    result: OfferResult,
    invoice_id: uuid.UUID,
    customer_id: uuid.UUID | None,
    coupon_codes: Sequence[str],
    invoice_total: Decimal,
) -> None:
    """Called when a bill is paid. Coupon usage is incremented atomically so a single-use code can't be reused."""
    coupons = {c.offer_id: c for c in (resolve_coupon(session, code) for code in coupon_codes)}
    for applied in result.applied:
        coupon = coupons.get(applied.offer_id)
        if coupon is not None:
            res = session.execute(
                update(Coupon)
                .where(
                    Coupon.id == coupon.id,
                    (Coupon.max_uses.is_(None)) | (Coupon.used_count < Coupon.max_uses),
                )
                .values(used_count=Coupon.used_count + 1)
            )
            if res.rowcount != 1:  # type: ignore[attr-defined]
                raise DomainError("Coupon has already been used", code="COUPON_USED")
        session.add(
            OfferRedemption(
                offer_id=applied.offer_id,
                coupon_id=coupon.id if coupon else None,
                invoice_id=invoice_id,
                customer_id=customer_id,
                amount=applied.amount,
                invoice_total=invoice_total,
            )
        )
    session.flush()


def reverse_redemptions(session: Session, invoice_id: uuid.UUID) -> None:
    for r in session.scalars(select(OfferRedemption).where(OfferRedemption.invoice_id == invoice_id)):
        r.reversed = True
        if r.coupon_id:
            session.execute(
                update(Coupon)
                .where(Coupon.id == r.coupon_id, Coupon.used_count > 0)
                .values(used_count=Coupon.used_count - 1)
            )


def campaign_coupon_stats(session: Session, campaign_id: uuid.UUID) -> dict[str, Any]:
    coupon_ids = list(session.scalars(select(Coupon.id).where(Coupon.campaign_id == campaign_id)))
    if not coupon_ids:
        return {"redemptions": 0, "salesFromRedemptions": "0.00", "discountGiven": "0.00"}
    row = session.execute(
        select(
            func.count(),
            func.coalesce(func.sum(OfferRedemption.invoice_total), 0),
            func.coalesce(func.sum(OfferRedemption.amount), 0),
        ).where(OfferRedemption.coupon_id.in_(coupon_ids), OfferRedemption.reversed.is_(False))
    ).one()
    return {
        "redemptions": int(row[0]),
        "salesFromRedemptions": f"{Decimal(row[1]):.2f}",
        "discountGiven": f"{Decimal(row[2]):.2f}",
    }
