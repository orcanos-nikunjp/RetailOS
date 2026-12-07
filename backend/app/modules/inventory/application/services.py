"""Inventory use cases: goods receipts, stock ledger, adjustments, stock queries (INV-03, 08, 09, 10)."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.modules.catalogue.application import services as catalogue
from app.modules.inventory.domain.ledger import (
    AdjustReason,
    MovementType,
    ensure_available,
    signed_adjustment,
)
from app.modules.inventory.infrastructure.models import (
    GoodsReceipt,
    GoodsReceiptLine,
    ReceiptSequence,
    StockBalance,
    StockMovement,
    Supplier,
)
from app.modules.settings.application.profile_query import active_profile
from app.modules.users.application import audit
from app.shared.kernel.actor import Actor
from app.shared.kernel.errors import DomainError, NotFound
from app.shared.kernel.money import money, qty

ZERO = Decimal("0")


def allow_negative_stock(session: Session) -> bool:
    profile = active_profile(session)
    return profile.feature("allow_negative_stock") or profile.feature("made_to_order")


def record_movement(
    session: Session,
    actor: Actor | None,
    *,
    variant_id: uuid.UUID,
    store_id: uuid.UUID,
    change: Decimal,
    type: MovementType,
    ref_type: str | None = None,
    ref_id: uuid.UUID | None = None,
    reason: str | None = None,
    unit_cost: Decimal | None = None,
    allow_negative: bool = True,
) -> StockMovement:
    """Append a ledger row and update the balance in the same transaction (row-locked)."""
    change = qty(change)
    session.execute(
        insert(StockBalance)
        .values(variant_id=variant_id, store_id=store_id, on_hand=0)
        .on_conflict_do_nothing(index_elements=["variant_id", "store_id"])
    )
    balance = session.scalars(
        select(StockBalance)
        .where(StockBalance.variant_id == variant_id, StockBalance.store_id == store_id)
        .with_for_update()
    ).one()
    session.refresh(balance)
    if not allow_negative:
        code = catalogue.get_variant(session, variant_id).item_code
        ensure_available(Decimal(balance.on_hand), change, False, code)
    balance.on_hand = Decimal(balance.on_hand) + change
    movement = StockMovement(
        variant_id=variant_id,
        store_id=store_id,
        qty=change,
        type=type.value,
        ref_type=ref_type,
        ref_id=ref_id,
        reason=reason,
        unit_cost=unit_cost,
        created_by=actor.user_id if actor else None,
    )
    session.add(movement)
    session.flush()
    return movement


def on_hand(session: Session, store_id: uuid.UUID, variant_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, Decimal]:
    ids = list(variant_ids)
    if not ids:
        return {}
    rows = session.execute(
        select(StockBalance.variant_id, StockBalance.on_hand).where(
            StockBalance.store_id == store_id, StockBalance.variant_id.in_(ids)
        )
    )
    found = {vid: Decimal(q) for vid, q in rows}
    return {vid: found.get(vid, ZERO) for vid in ids}


# ---------- suppliers ----------


def create_supplier(session: Session, actor: Actor, data: dict[str, Any]) -> Supplier:
    supplier = Supplier(**data, created_by=actor.user_id)
    session.add(supplier)
    session.flush()
    audit.record(session, actor, "create", "supplier", supplier.id, after={"name": supplier.name})
    return supplier


def list_suppliers(session: Session) -> list[Supplier]:
    return list(session.scalars(select(Supplier).order_by(Supplier.name)))


# ---------- goods receipts ----------


def _next_receipt_number(session: Session, store_id: uuid.UUID) -> int:
    stmt = (
        insert(ReceiptSequence)
        .values(store_id=store_id, last_value=1)
        .on_conflict_do_update(index_elements=["store_id"], set_={"last_value": ReceiptSequence.last_value + 1})
        .returning(ReceiptSequence.last_value)
    )
    return int(session.execute(stmt).scalar_one())


def create_goods_receipt(session: Session, actor: Actor, data: dict[str, Any]) -> GoodsReceipt:
    """One receipt with many lines; every line adds a RECEIPT movement (INV-03)."""
    lines = data.get("lines") or []
    if not lines:
        raise DomainError("Add at least one item to the receipt", code="RECEIPT_EMPTY")
    if data.get("supplier_id") and session.get(Supplier, data["supplier_id"]) is None:
        raise NotFound("Supplier not found", code="SUPPLIER_NOT_FOUND")
    merged: dict[uuid.UUID, dict[str, Decimal]] = {}
    for line in lines:
        q = qty(line["qty"])
        if q <= 0:
            raise DomainError("Quantity must be more than zero", code="INVALID_QUANTITY")
        variant = catalogue.get_variant(session, line["variant_id"])
        cost = money(line["unit_cost"]) if line.get("unit_cost") is not None else Decimal(variant.cost_price)
        slot = merged.setdefault(variant.id, {"qty": ZERO, "cost": cost})
        slot["qty"] += q
        slot["cost"] = cost
    receipt = GoodsReceipt(
        store_id=actor.store_id,
        number=_next_receipt_number(session, actor.store_id),
        supplier_id=data.get("supplier_id"),
        supplier_invoice_no=data.get("supplier_invoice_no"),
        invoice_date=data.get("invoice_date"),
        notes=data.get("notes"),
        created_by=actor.user_id,
    )
    receipt.lines = [GoodsReceiptLine(variant_id=vid, qty=v["qty"], unit_cost=v["cost"]) for vid, v in merged.items()]
    receipt.total_cost = money(sum((v["qty"] * v["cost"] for v in merged.values()), ZERO))
    session.add(receipt)
    session.flush()
    for line in receipt.lines:
        record_movement(
            session,
            actor,
            variant_id=line.variant_id,
            store_id=receipt.store_id,
            change=line.qty,
            type=MovementType.RECEIPT,
            ref_type="goods_receipt",
            ref_id=receipt.id,
            unit_cost=line.unit_cost,
        )
    audit.record(
        session,
        actor,
        "create",
        "goods_receipt",
        receipt.id,
        after={"number": receipt.number, "lines": len(receipt.lines), "total_cost": receipt.total_cost},
    )
    return receipt


def get_goods_receipt(session: Session, receipt_id: uuid.UUID) -> GoodsReceipt:
    receipt = session.get(GoodsReceipt, receipt_id)
    if receipt is None:
        raise NotFound("Goods receipt not found", code="RECEIPT_NOT_FOUND")
    return receipt


def list_goods_receipts(
    session: Session, store_id: uuid.UUID, after_id: uuid.UUID | None, limit: int
) -> list[GoodsReceipt]:
    stmt = select(GoodsReceipt).where(GoodsReceipt.store_id == store_id)
    if after_id:
        stmt = stmt.where(GoodsReceipt.id < after_id)
    return list(session.scalars(stmt.order_by(GoodsReceipt.id.desc()).limit(limit)))


# ---------- adjustments ----------


def adjust_stock(session: Session, actor: Actor, data: dict[str, Any]) -> StockMovement:
    """Damage, loss, found or sample with a reason code; admin only, audited (INV-08)."""
    try:
        reason = AdjustReason(data["reason_code"])
    except ValueError as exc:
        raise DomainError("Unknown reason code", code="INVALID_REASON") from exc
    variant = catalogue.get_variant(session, data["variant_id"])
    change = signed_adjustment(reason, qty(data["qty"]))
    movement = record_movement(
        session,
        actor,
        variant_id=variant.id,
        store_id=actor.store_id,
        change=change,
        type=MovementType.ADJUST,
        ref_type="adjustment",
        reason=f"{reason}: {data.get('note') or ''}".strip(": "),
        allow_negative=False,
    )
    audit.record(
        session,
        actor,
        "adjust",
        "stock",
        variant.id,
        after={
            "item_code": variant.item_code,
            "change": change,
            "reason": reason.value,
            "note": data.get("note"),
        },
    )
    return movement


# ---------- queries ----------


def list_movements(
    session: Session,
    store_id: uuid.UUID,
    variant_id: uuid.UUID | None,
    type_: str | None,
    date_from: datetime | None,
    date_to: datetime | None,
    after_id: uuid.UUID | None,
    limit: int,
) -> list[StockMovement]:
    stmt = select(StockMovement).where(StockMovement.store_id == store_id)
    if variant_id:
        stmt = stmt.where(StockMovement.variant_id == variant_id)
    if type_:
        stmt = stmt.where(StockMovement.type == type_)
    if date_from:
        stmt = stmt.where(StockMovement.at >= date_from)
    if date_to:
        stmt = stmt.where(StockMovement.at < date_to)
    if after_id:
        stmt = stmt.where(StockMovement.id < after_id)
    return list(session.scalars(stmt.order_by(StockMovement.id.desc()).limit(limit)))


def stock_rows(
    session: Session,
    store_id: uuid.UUID,
    variant_id: uuid.UUID | None,
    low_only: bool = False,
    limit: int = 200,
) -> list[tuple[Any, Decimal]]:
    """Variants with their on-hand quantity; low_only keeps items at or below their reorder level."""
    variants = catalogue.active_variants(
        session, variant_id=variant_id, reorder_only=low_only, limit=None if low_only else limit
    )
    balances = on_hand(session, store_id, [v.id for v in variants])
    rows = [(v, balances[v.id]) for v in variants]
    if low_only:
        rows = [(v, q) for v, q in rows if q <= Decimal(v.reorder_level)]
    return rows[:limit]


def movements_since(
    session: Session,
    store_id: uuid.UUID,
    variant_ids: list[uuid.UUID],
    since: datetime,
    exclude_types: tuple[str, ...] = (),
) -> dict[uuid.UUID, Decimal]:
    """Net movement per variant after a moment (used by stock counts to adjust for sales during a count)."""
    if not variant_ids:
        return {}
    stmt = select(StockMovement.variant_id, StockMovement.qty).where(
        StockMovement.store_id == store_id,
        StockMovement.variant_id.in_(variant_ids),
        StockMovement.at > since,
    )
    if exclude_types:
        stmt = stmt.where(StockMovement.type.not_in(exclude_types))
    out: dict[uuid.UUID, Decimal] = {}
    for vid, q in session.execute(stmt):
        out[vid] = out.get(vid, ZERO) + Decimal(q)
    return out
