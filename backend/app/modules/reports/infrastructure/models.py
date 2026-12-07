from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.db.base import Base, Entity


class SavedReport(Entity, Base):
    __tablename__ = "saved_report"
    __table_args__ = {"schema": "reports"}
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(10), default="AI")  # AI or STANDARD
    report_key: Mapped[str | None] = mapped_column(String(40))
    question: Mapped[str | None] = mapped_column(String(500))
    query_plan: Mapped[dict[str, Any]] = mapped_column(default=dict)
    owner_id: Mapped[uuid.UUID] = mapped_column(index=True)
    schedule: Mapped[dict[str, Any] | None] = mapped_column(default=None)
