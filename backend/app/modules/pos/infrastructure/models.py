from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.shared.db.base import Base, Entity, Quantity
from app.shared.kernel.ids import new_id, utcnow

S = {"schema": "pos"}
ZERO = Decimal("0")


class Invoice(Entity, Base):
    """Immutable once PAID; corrections are credit notes."""

    __tablename__ = "invoice"
    __table_args__ = (
        UniqueConstraint("store_id", "number"),
        Index("ix_invoice_store_status_paid", "store_id", "status", "paid_at"),
        S,
    )
    store_id: Mapped[uuid.UUID]
    number: Mapped[str | None] = mapped_column(String(40))
    fy: Mapped[str | None] = mapped_column(String(5))
    status: Mapped[str] = mapped_column(String(10), default="DRAFT")
    customer_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    customer_name: Mapped[str | None] = mapped_column(String(120))
    customer_gstin: Mapped[str | None] = mapped_column(String(15))
    place_of_supply: Mapped[str | None] = mapped_column(String(2))
    interstate: Mapped[bool] = mapped_column(default=False)
    cashier_id: Mapped[uuid.UUID] = mapped_column(index=True)
    cashier_name: Mapped[str] = mapped_column(String(120), default="")
    bill_discount: Mapped[dict[str, Any] | None] = mapped_column(default=None)  # {"kind","value"}
    coupon_codes: Mapped[list[Any]] = mapped_column(default=list)
    offers_applied: Mapped[list[Any]] = mapped_column(default=list)  # snapshot [{offerId,name,amount}]
    discount_approved_by: Mapped[str | None] = mapped_column(String(60))
    subtotal: Mapped[Decimal] = mapped_column(default=ZERO)
    line_discount_total: Mapped[Decimal] = mapped_column(default=ZERO)
    offer_discount_total: Mapped[Decimal] = mapped_column(default=ZERO)
    bill_discount_total: Mapped[Decimal] = mapped_column(default=ZERO)
    discount_total: Mapped[Decimal] = mapped_column(default=ZERO)
    taxable_total: Mapped[Decimal] = mapped_column(default=ZERO)
    tax_total: Mapped[Decimal] = mapped_column(default=ZERO)
    round_off: Mapped[Decimal] = mapped_column(default=ZERO)
    grand_total: Mapped[Decimal] = mapped_column(default=ZERO)
    change_given: Mapped[Decimal] = mapped_column(default=ZERO)
    paid_at: Mapped[datetime | None] = mapped_column(index=True)
    held_at: Mapped[datetime | None]
    cancelled_at: Mapped[datetime | None]
    cancelled_by: Mapped[str | None] = mapped_column(String(60))
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    pdf_key: Mapped[str | None] = mapped_column(String(200))
    lines: Mapped[list[InvoiceLine]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", order_by="InvoiceLine.position"
    )
    payments: Mapped[list[Payment]] = relationship(lazy="selectin", cascade="all, delete-orphan")


class InvoiceLine(Base):
    """Price, tax and discounts are snapshotted at sale time (old bills never change)."""

    __tablename__ = "invoice_line"
    __table_args__ = S
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("pos.invoice.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(default=0)
    variant_id: Mapped[uuid.UUID] = mapped_column(index=True)
    product_id: Mapped[uuid.UUID]
    department_id: Mapped[uuid.UUID]
    category_id: Mapped[uuid.UUID]
    category_path: Mapped[list[Any]] = mapped_column(default=list)
    brand: Mapped[str | None] = mapped_column(String(80))
    item_code: Mapped[str] = mapped_column(String(60))
    name: Mapped[str] = mapped_column(String(160))
    variant_attributes: Mapped[dict[str, Any]] = mapped_column(default=dict)
    hsn: Mapped[str] = mapped_column(String(8))
    qty: Mapped[Decimal] = mapped_column(Quantity)
    unit_price: Mapped[Decimal] = mapped_column()
    list_price: Mapped[Decimal] = mapped_column()
    mrp: Mapped[Decimal] = mapped_column()
    cost_price: Mapped[Decimal] = mapped_column()
    base_gst_rate: Mapped[Decimal] = mapped_column()
    tax_slabs: Mapped[list[Any]] = mapped_column(default=list)
    manual_discount: Mapped[dict[str, Any] | None] = mapped_column(default=None)
    is_gift: Mapped[bool] = mapped_column(default=False)
    line_discount: Mapped[Decimal] = mapped_column(default=ZERO)
    offer_discount: Mapped[Decimal] = mapped_column(default=ZERO)
    offer_ids: Mapped[list[Any]] = mapped_column(default=list)
    offer_names: Mapped[list[Any]] = mapped_column(default=list)
    bill_discount: Mapped[Decimal] = mapped_column(default=ZERO)
    taxable_value: Mapped[Decimal] = mapped_column(default=ZERO)
    gst_rate: Mapped[Decimal] = mapped_column(default=ZERO)
    cgst: Mapped[Decimal] = mapped_column(default=ZERO)
    sgst: Mapped[Decimal] = mapped_column(default=ZERO)
    igst: Mapped[Decimal] = mapped_column(default=ZERO)
    line_total: Mapped[Decimal] = mapped_column(default=ZERO)
    returned_qty: Mapped[Decimal] = mapped_column(Quantity, default=ZERO)


class Payment(Base):
    __tablename__ = "payment"
    __table_args__ = S
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("pos.invoice.id"), index=True)
    mode: Mapped[str] = mapped_column(String(15))
    amount: Mapped[Decimal] = mapped_column()
    reference: Mapped[str | None] = mapped_column(String(60))
    tendered: Mapped[Decimal | None] = mapped_column()
    at: Mapped[datetime] = mapped_column(default=utcnow)


class CreditNote(Entity, Base):
    __tablename__ = "credit_note"
    __table_args__ = (UniqueConstraint("store_id", "number"), S)
    store_id: Mapped[uuid.UUID]
    number: Mapped[str] = mapped_column(String(40))
    fy: Mapped[str] = mapped_column(String(5))
    original_invoice_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("pos.invoice.id"), index=True)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    reason: Mapped[str] = mapped_column(Text)
    refund_mode: Mapped[str] = mapped_column(String(15))  # CASH, UPI, CARD, STORE_CREDIT, CREDIT_NOTE
    total: Mapped[Decimal] = mapped_column()
    taxable_total: Mapped[Decimal] = mapped_column(default=ZERO)
    tax_total: Mapped[Decimal] = mapped_column(default=ZERO)
    redeemed_amount: Mapped[Decimal] = mapped_column(default=ZERO)
    approved_by: Mapped[str | None] = mapped_column(String(60))
    lines: Mapped[list[CreditNoteLine]] = relationship(lazy="selectin", cascade="all, delete-orphan")


class CreditNoteLine(Base):
    __tablename__ = "credit_note_line"
    __table_args__ = S
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    credit_note_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("pos.credit_note.id"), index=True)
    invoice_line_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("pos.invoice_line.id"))
    variant_id: Mapped[uuid.UUID]
    qty: Mapped[Decimal] = mapped_column(Quantity)
    amount: Mapped[Decimal] = mapped_column()
    taxable_value: Mapped[Decimal] = mapped_column()
    gst_rate: Mapped[Decimal] = mapped_column()
    cgst: Mapped[Decimal] = mapped_column()
    sgst: Mapped[Decimal] = mapped_column()
    igst: Mapped[Decimal] = mapped_column()


class DocumentSequence(Base):
    """Per store, financial year and document kind; incremented atomically, never reused."""

    __tablename__ = "document_sequence"
    __table_args__ = S
    store_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    fy: Mapped[str] = mapped_column(String(5), primary_key=True)
    kind: Mapped[str] = mapped_column(String(5), primary_key=True)
    last_value: Mapped[int] = mapped_column(default=0)


class CashSession(Entity, Base):
    __tablename__ = "cash_session"
    __table_args__ = S
    store_id: Mapped[uuid.UUID]
    user_id: Mapped[uuid.UUID] = mapped_column(index=True)
    opened_at: Mapped[datetime] = mapped_column(default=utcnow)
    opening_cash: Mapped[Decimal] = mapped_column()
    closed_at: Mapped[datetime | None]
    expected_cash: Mapped[Decimal | None] = mapped_column()
    counted_cash: Mapped[Decimal | None] = mapped_column()
    difference: Mapped[Decimal | None] = mapped_column()
