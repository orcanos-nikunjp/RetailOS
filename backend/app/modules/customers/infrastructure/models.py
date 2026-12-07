from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.db.base import Base, Entity
from app.shared.kernel.ids import new_id, utcnow

S = {"schema": "customers"}


class Customer(Entity, Base):
    """Personal data: masked in logs, never sent to AI, anonymisable on request (CUS-07)."""

    __tablename__ = "customer"
    __table_args__ = S
    mobile: Mapped[str | None] = mapped_column(String(15), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str | None] = mapped_column(String(160))
    birthday: Mapped[date | None]
    anniversary: Mapped[date | None]
    gender: Mapped[str | None] = mapped_column(String(10))
    state_code: Mapped[str | None] = mapped_column(String(2))
    gstin: Mapped[str | None] = mapped_column(String(15))
    preferences: Mapped[dict[str, Any]] = mapped_column(default=dict)
    mobile_verified: Mapped[bool] = mapped_column(default=False)
    source: Mapped[str] = mapped_column(String(20), default="counter")
    loyalty_points: Mapped[int] = mapped_column(default=0)
    store_credit: Mapped[Decimal] = mapped_column(default=Decimal("0"))
    total_spend: Mapped[Decimal] = mapped_column(default=Decimal("0"))
    visits: Mapped[int] = mapped_column(default=0)
    last_visit_at: Mapped[datetime | None]
    anonymised_at: Mapped[datetime | None]


class Consent(Base):
    """Full consent history; the latest row per purpose is the current state (CUS-03)."""

    __tablename__ = "consent"
    __table_args__ = (Index("ix_consent_customer_purpose_at", "customer_id", "purpose", "at"), S)
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.customer.id"))
    purpose: Mapped[str] = mapped_column(String(20))
    granted: Mapped[bool]
    source: Mapped[str] = mapped_column(String(30))
    at: Mapped[datetime] = mapped_column(default=utcnow)


class Segment(Entity, Base):
    __tablename__ = "segment"
    __table_args__ = S
    name: Mapped[str] = mapped_column(String(80), unique=True)
    rules: Mapped[dict[str, Any]] = mapped_column(default=dict)


class OtpChallenge(Base):
    __tablename__ = "otp_challenge"
    __table_args__ = S
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    mobile: Mapped[str] = mapped_column(String(15), index=True)
    code_digest: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime]
    attempts: Mapped[int] = mapped_column(default=0)
    verified: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
