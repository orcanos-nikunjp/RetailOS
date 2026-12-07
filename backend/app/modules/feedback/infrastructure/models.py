from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.db.base import Base, Entity


class Feedback(Entity, Base):
    __tablename__ = "feedback"
    __table_args__ = {"schema": "feedback"}
    store_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(unique=True)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    ratings: Mapped[dict[str, Any]] = mapped_column(default=dict)  # product, staff, store, price -> 1..5
    comment: Mapped[str | None] = mapped_column(Text)
    low_rating: Mapped[bool] = mapped_column(default=False, index=True)
    status: Mapped[str] = mapped_column(String(10), default="NEW")  # NEW, RESOLVED
    reply: Mapped[str | None] = mapped_column(Text)
    replied_by: Mapped[str | None] = mapped_column(String(60))
    replied_at: Mapped[datetime | None]
