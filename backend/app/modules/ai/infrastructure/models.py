from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import Numeric, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.db.base import Base
from app.shared.kernel.ids import new_id, utcnow


class AICallLog(Base):
    """Every AI call: feature, user, model, tokens, cost, outcome. Never personal data (AI governance)."""

    __tablename__ = "ai_call_log"
    __table_args__ = {"schema": "ai"}
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    feature: Mapped[str] = mapped_column(String(40))
    user_id: Mapped[uuid.UUID | None]
    model: Mapped[str] = mapped_column(String(60), default="")
    tokens_in: Mapped[int] = mapped_column(default=0)
    tokens_out: Mapped[int] = mapped_column(default=0)
    cost: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal("0"))
    status: Mapped[str] = mapped_column(String(20))
    error_code: Mapped[str | None] = mapped_column(String(40))
    latency_ms: Mapped[int] = mapped_column(default=0)
    at: Mapped[datetime] = mapped_column(default=utcnow, index=True)
    note: Mapped[str | None] = mapped_column(Text)
