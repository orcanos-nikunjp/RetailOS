from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Header
from fastapi.responses import JSONResponse
from pydantic import Field
from sqlalchemy.orm import Session

from app.modules.inventory.application import services as svc
from app.modules.users.api.deps import current_actor, require
from app.shared.api.http import idempotent
from app.shared.api.schemas import ApiModel, MoneyStr, Page, QtyStr, clamp_limit, decode_cursor, encode_cursor
from app.shared.db.base import get_session
from app.shared.kernel.actor import Actor, Perm

router = APIRouter(tags=["inventory"])


class SupplierIn(ApiModel):
    name: str = Field(min_length=1, max_length=120)
    gstin: str | None = Field(default=None, min_length=15, max_length=15)
    phone: str | None = Field(default=None, max_length=20)
    address: str | None = Field(default=None, max_length=500)


class SupplierOut(SupplierIn):
    id: uuid.UUID


class ReceiptLineIn(ApiModel):
    variant_id: uuid.UUID
    qty: Decimal = Field(gt=0, le=100000)
    unit_cost: Decimal | None = Field(default=None, ge=0)


class ReceiptIn(ApiModel):
    supplier_id: uuid.UUID | None = None
    supplier_invoice_no: str | None = Field(default=None, max_length=40)
    invoice_date: date | None = None
    notes: str | None = Field(default=None, max_length=500)
    lines: list[ReceiptLineIn] = Field(min_length=1, max_length=1000)


class ReceiptLineOut(ApiModel):
    id: uuid.UUID
    variant_id: uuid.UUID
    qty: QtyStr
    unit_cost: MoneyStr


class ReceiptOut(ApiModel):
    id: uuid.UUID
    number: int
    supplier_id: uuid.UUID | None
    supplier_invoice_no: str | None
    invoice_date: date | None
    total_cost: MoneyStr
    created_at: datetime
    lines: list[ReceiptLineOut]


class AdjustIn(ApiModel):
    variant_id: uuid.UUID
    qty: Decimal = Field(gt=-100000, lt=100000)
    reason_code: str
    note: str | None = Field(default=None, max_length=200)


class MovementOut(ApiModel):
    id: uuid.UUID
    variant_id: uuid.UUID
    qty: QtyStr
    type: str
    ref_type: str | None
    ref_id: uuid.UUID | None
    reason: str | None
    at: datetime


class StockOut(ApiModel):
    variant_id: uuid.UUID
    item_code: str
    on_hand: QtyStr
    reorder_level: QtyStr
    low: bool


@router.get("/suppliers", response_model=list[SupplierOut])
def list_suppliers(
    _: Actor = Depends(current_actor), session: Session = Depends(get_session, scope="function")
) -> list[Any]:
    return svc.list_suppliers(session)


@router.post("/suppliers", response_model=SupplierOut, status_code=201)
def create_supplier(
    body: SupplierIn,
    actor: Actor = Depends(require(Perm.INVENTORY_RECEIVE)),
    session: Session = Depends(get_session, scope="function"),
) -> Any:
    return svc.create_supplier(session, actor, body.model_dump())


@router.post("/goods-receipts", response_model=ReceiptOut, status_code=201)
def create_receipt(
    body: ReceiptIn,
    idempotency_key: str | None = Header(default=None),
    actor: Actor = Depends(require(Perm.INVENTORY_RECEIVE)),
    session: Session = Depends(get_session, scope="function"),
) -> JSONResponse:
    """Stock intake; Idempotency-Key makes a double tap or retry safe (INV-03)."""
    return idempotent(
        session,
        actor,
        idempotency_key,
        "goods-receipts",
        body,
        lambda: ReceiptOut.model_validate(svc.create_goods_receipt(session, actor, body.model_dump())),
        status_code=201,
    )


@router.get("/goods-receipts", response_model=Page[ReceiptOut])
def list_receipts(
    limit: int = 50,
    cursor: str | None = None,
    actor: Actor = Depends(current_actor),
    session: Session = Depends(get_session, scope="function"),
) -> Page[ReceiptOut]:
    limit = clamp_limit(limit)
    rows = svc.list_goods_receipts(session, actor.store_id, decode_cursor(cursor), limit + 1)
    return Page[ReceiptOut](
        items=[ReceiptOut.model_validate(r) for r in rows[:limit]],
        next_cursor=encode_cursor(rows[limit - 1].id) if len(rows) > limit else None,
    )


@router.get("/goods-receipts/{receipt_id}", response_model=ReceiptOut)
def get_receipt(
    receipt_id: uuid.UUID,
    _: Actor = Depends(current_actor),
    session: Session = Depends(get_session, scope="function"),
) -> Any:
    return svc.get_goods_receipt(session, receipt_id)


@router.post("/stock-adjustments", response_model=MovementOut, status_code=201)
def adjust(
    body: AdjustIn,
    actor: Actor = Depends(require(Perm.INVENTORY_ADJUST)),
    session: Session = Depends(get_session, scope="function"),
) -> Any:
    return svc.adjust_stock(session, actor, body.model_dump())


@router.get("/stock", response_model=list[StockOut])
def stock(
    variant_id: uuid.UUID | None = None,
    low_only: bool = False,
    store_id: uuid.UUID | None = None,
    actor: Actor = Depends(current_actor),
    session: Session = Depends(get_session, scope="function"),
) -> list[StockOut]:
    rows = svc.stock_rows(session, store_id or actor.store_id, variant_id, low_only)
    return [
        StockOut(
            variant_id=v.id,
            item_code=v.item_code,
            on_hand=q,
            reorder_level=v.reorder_level,
            low=bool(v.reorder_level and q <= v.reorder_level),
        )
        for v, q in rows
    ]


@router.get("/stock-movements", response_model=Page[MovementOut])
def movements(
    variant_id: uuid.UUID | None = None,
    type: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: int = 50,
    cursor: str | None = None,
    actor: Actor = Depends(current_actor),
    session: Session = Depends(get_session, scope="function"),
) -> Page[MovementOut]:
    limit = clamp_limit(limit)
    rows = svc.list_movements(
        session, actor.store_id, variant_id, type, date_from, date_to, decode_cursor(cursor), limit + 1
    )
    return Page[MovementOut](
        items=[MovementOut.model_validate(r) for r in rows[:limit]],
        next_cursor=encode_cursor(rows[limit - 1].id) if len(rows) > limit else None,
    )
