from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.db.base import Base
from app.shared.kernel.ids import new_id, utcnow


class Message(Base):
    """Outbox for every outgoing message; the worker sends due rows with retries (WHA-04)."""

    __tablename__ = "message"
    __table_args__ = (
        Index("ix_message_due", "status", "next_attempt_at"),
        Index("ix_message_customer", "customer_id", "created_at"),
        {"schema": "messaging"},
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    customer_id: Mapped[uuid.UUID | None]
    to_mobile: Mapped[str] = mapped_column(String(15))
    channel: Mapped[str] = mapped_column(String(20), default="WHATSAPP")
    category: Mapped[str] = mapped_column(String(20))
    template: Mapped[str] = mapped_column(String(80))
    language: Mapped[str] = mapped_column(String(10), default="en")
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)  # params, media_key, media_name
    status: Mapped[str] = mapped_column(String(12), default="QUEUED")
    provider_id: Mapped[str | None] = mapped_column(String(120), index=True)
    error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(default=utcnow)
    ref_type: Mapped[str | None] = mapped_column(String(30))
    ref_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    sent_at: Mapped[datetime | None]
    delivered_at: Mapped[datetime | None]
    read_at: Mapped[datetime | None]
