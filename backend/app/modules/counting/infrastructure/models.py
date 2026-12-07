from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.shared.db.base import Base, Entity, Quantity
from app.shared.kernel.ids import new_id, utcnow

S = {"schema": "counting"}


class CountSession(Entity, Base):
    __tablename__ = "count_session"
    __table_args__ = S
    store_id: Mapped[uuid.UUID] = mapped_column(index=True)
    name: Mapped[str] = mapped_column(String(120))
    scope: Mapped[dict[str, Any]] = mapped_column(default=dict)  # {"kind": "all"|"department"|"category", "ids": []}
    status: Mapped[str] = mapped_column(String(12), default="OPEN")  # OPEN, APPROVED, CANCELLED
    snapshot_at: Mapped[datetime] = mapped_column(default=utcnow)
    approved_by: Mapped[str | None] = mapped_column(String(60))
    approved_at: Mapped[datetime | None]
    lines: Mapped[list[CountLine]] = relationship(lazy="selectin", cascade="all, delete-orphan")


class CountLine(Base):
    __tablename__ = "count_line"
    __table_args__ = (UniqueConstraint("session_id", "variant_id"), S)
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("counting.count_session.id"), index=True)
    variant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("catalogue.product_variant.id"))
    expected_qty: Mapped[Decimal] = mapped_column(Quantity)
    counted_qty: Mapped[Decimal] = mapped_column(Quantity, default=Decimal("0"))
    unit_cost: Mapped[Decimal] = mapped_column(default=Decimal("0"))
    recount: Mapped[bool] = mapped_column(default=False)


class CountScan(Base):
    """Every scan from every counter; client_scan_id makes offline re-sends safe."""

    __tablename__ = "count_scan"
    __table_args__ = (UniqueConstraint("session_id", "client_scan_id"), S)
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("counting.count_session.id"), index=True)
    variant_id: Mapped[uuid.UUID]
    qty: Mapped[Decimal] = mapped_column(Quantity)
    mode: Mapped[str] = mapped_column(String(10), default="ADD")  # ADD or SET
    client_scan_id: Mapped[str | None] = mapped_column(String(64))
    user_id: Mapped[uuid.UUID]
    at: Mapped[datetime] = mapped_column(default=utcnow)
