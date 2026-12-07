from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.shared.db.base import Base, Entity, Quantity
from app.shared.kernel.ids import new_id, utcnow

S = {"schema": "inventory"}


class Supplier(Entity, Base):
    __tablename__ = "supplier"
    __table_args__ = S
    name: Mapped[str] = mapped_column(String(120))
    gstin: Mapped[str | None] = mapped_column(String(15))
    phone: Mapped[str | None] = mapped_column(String(20))
    address: Mapped[str | None] = mapped_column(Text)


class GoodsReceipt(Entity, Base):
    __tablename__ = "goods_receipt"
    __table_args__ = S
    store_id: Mapped[uuid.UUID] = mapped_column(index=True)
    number: Mapped[int] = mapped_column(index=True)
    supplier_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("inventory.supplier.id"))
    supplier_invoice_no: Mapped[str | None] = mapped_column(String(40))
    invoice_date: Mapped[date | None]
    notes: Mapped[str | None] = mapped_column(Text)
    total_cost: Mapped[Decimal] = mapped_column(default=Decimal("0"))
    lines: Mapped[list[GoodsReceiptLine]] = relationship(lazy="selectin", cascade="all, delete-orphan")


class GoodsReceiptLine(Base):
    __tablename__ = "goods_receipt_line"
    __table_args__ = (CheckConstraint("qty > 0", name="qty_positive"), S)
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    receipt_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("inventory.goods_receipt.id"), index=True)
    variant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("catalogue.product_variant.id"))
    qty: Mapped[Decimal] = mapped_column(Quantity)
    unit_cost: Mapped[Decimal] = mapped_column()


class StockMovement(Base):
    """Append-only stock ledger; the source of truth for on-hand quantity (INV-09)."""

    __tablename__ = "stock_movement"
    __table_args__ = (
        Index("ix_stock_movement_variant_store_at", "variant_id", "store_id", "at"),
        Index("ix_stock_movement_ref", "ref_type", "ref_id"),
        S,
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    variant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("catalogue.product_variant.id"))
    store_id: Mapped[uuid.UUID]
    location: Mapped[str] = mapped_column(String(30), default="MAIN")
    qty: Mapped[Decimal] = mapped_column(Quantity)
    type: Mapped[str] = mapped_column(String(10))
    ref_type: Mapped[str | None] = mapped_column(String(30))
    ref_id: Mapped[uuid.UUID | None]
    reason: Mapped[str | None] = mapped_column(String(200))
    unit_cost: Mapped[Decimal | None] = mapped_column()
    at: Mapped[datetime] = mapped_column(default=utcnow)
    created_by: Mapped[uuid.UUID | None]


class StockBalance(Base):
    """Read model kept in step with the ledger inside the same transaction."""

    __tablename__ = "stock_balance"
    __table_args__ = (UniqueConstraint("variant_id", "store_id"), S)
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    variant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("catalogue.product_variant.id"))
    store_id: Mapped[uuid.UUID]
    on_hand: Mapped[Decimal] = mapped_column(Quantity, default=Decimal("0"))
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class ReceiptSequence(Base):
    __tablename__ = "receipt_sequence"
    __table_args__ = S
    store_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    last_value: Mapped[int] = mapped_column(default=0)
