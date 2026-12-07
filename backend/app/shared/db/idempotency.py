"""Idempotency-Key support: a retried request returns the stored response instead of acting twice."""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import String, UniqueConstraint, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.shared.db.base import Base
from app.shared.kernel.errors import BadRequest, Conflict, DomainError
from app.shared.kernel.ids import new_id, utcnow


class IdempotencyRecord(Base):
    __tablename__ = "idempotency_record"
    __table_args__ = (UniqueConstraint("user_id", "key", "endpoint"), {"schema": "core"})
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID]
    key: Mapped[str] = mapped_column(String(100))
    endpoint: Mapped[str] = mapped_column(String(200))
    request_digest: Mapped[str] = mapped_column(String(64))
    status_code: Mapped[int]
    response: Mapped[dict[str, Any]]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class Idempotency:
    def __init__(self, session: Session, user_id: uuid.UUID, key: str | None, endpoint: str) -> None:
        if not key:
            raise BadRequest("Idempotency-Key header is required", code="IDEMPOTENCY_KEY_REQUIRED")
        if len(key) > 100:
            raise DomainError("Idempotency-Key is too long", code="IDEMPOTENCY_KEY_INVALID")
        self.session, self.user_id, self.key, self.endpoint = session, user_id, key, endpoint

    def previous(self, request_body: str) -> IdempotencyRecord | None:
        rec = self.session.scalar(
            select(IdempotencyRecord).where(
                IdempotencyRecord.user_id == self.user_id,
                IdempotencyRecord.key == self.key,
                IdempotencyRecord.endpoint == self.endpoint,
            )
        )
        if rec and rec.request_digest != _digest(request_body):
            raise Conflict("This Idempotency-Key was used with a different request", code="IDEMPOTENCY_KEY_REUSED")
        return rec

    def save(self, request_body: str, status_code: int, response: dict[str, Any]) -> None:
        self.session.add(
            IdempotencyRecord(
                user_id=self.user_id,
                key=self.key,
                endpoint=self.endpoint,
                request_digest=_digest(request_body),
                status_code=status_code,
                response=response,
            )
        )
        self.session.flush()


def _digest(body: str) -> str:
    return hashlib.sha256(body.encode()).hexdigest()
