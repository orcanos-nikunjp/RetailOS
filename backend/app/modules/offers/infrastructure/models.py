from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.db.base import Base, Entity
from app.shared.kernel.ids import new_id, utcnow

S = {"schema": "offers"}


class OfferRow(Entity, Base):
    __tablename__ = "offer"
    __table_args__ = S
    name: Mapped[str] = mapped_column(String(120))
    type: Mapped[str] = mapped_column(String(20))
    rules: Mapped[dict[str, Any]] = mapped_column(default=dict)  # type parameters
    scope: Mapped[dict[str, Any]] = mapped_column(default=dict)  # {"kind": "category", "ids": [...]}
    starts_at: Mapped[datetime | None]
    ends_at: Mapped[datetime | None]
    days_of_week: Mapped[list[Any]] = mapped_column(default=list)
    min_bill_value: Mapped[Decimal] = mapped_column(default=Decimal("0"))
    max_uses_per_customer: Mapped[int | None]
    priority: Mapped[int] = mapped_column(default=100)
    stackable: Mapped[bool] = mapped_column(default=False)
    requires_coupon: Mapped[bool] = mapped_column(default=False)
    is_season_sale: Mapped[bool] = mapped_column(default=False)
    is_active: Mapped[bool] = mapped_column(default=True)


class Coupon(Entity, Base):
    __tablename__ = "coupon"
    __table_args__ = S
    offer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("offers.offer.id"), index=True)
    code: Mapped[str] = mapped_column(String(30), unique=True)
    max_uses: Mapped[int | None] = mapped_column(default=1)  # None = unlimited (multi-use)
    used_count: Mapped[int] = mapped_column(default=0)
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    customer_id: Mapped[uuid.UUID | None]
    is_active: Mapped[bool] = mapped_column(default=True)


class OfferRedemption(Base):
    __tablename__ = "offer_redemption"
    __table_args__ = S
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    offer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("offers.offer.id"), index=True)
    coupon_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("offers.coupon.id"), index=True)
    invoice_id: Mapped[uuid.UUID] = mapped_column(index=True)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    amount: Mapped[Decimal] = mapped_column()
    invoice_total: Mapped[Decimal] = mapped_column(default=Decimal("0"))
    reversed: Mapped[bool] = mapped_column(default=False)
    at: Mapped[datetime] = mapped_column(default=utcnow)
