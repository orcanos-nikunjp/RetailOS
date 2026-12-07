"""Audit trail: the one place that writes users.audit_log. Other modules call `record`."""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.users.infrastructure.models import AuditLog
from app.shared.kernel.actor import Actor

# Fields never written to the audit log (NFR-07: personal data and secrets masked).
MASKED = {
    "password",
    "password_hash",
    "pin",
    "pin_hash",
    "otp",
    "token",
    "mobile",
    "email",
    "api_key",
    "access_token",
    "app_secret",
}


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: ("***" if k in MASKED else _jsonable(v)) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_jsonable(v) for v in value]
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


def snapshot(obj: Any, fields: list[str]) -> dict[str, Any]:
    return {f: _jsonable(getattr(obj, f)) for f in fields}


def record(
    session: Session,
    actor: Actor | None,
    action: str,
    entity: str,
    entity_id: Any = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> None:
    session.add(
        AuditLog(
            user_id=actor.user_id if actor else None,
            username=actor.username if actor else "system",
            action=action,
            entity=entity,
            entity_id=str(entity_id) if entity_id is not None else None,
            before=_jsonable(before) if before is not None else None,
            after=_jsonable(after) if after is not None else None,
            ip=actor.ip if actor else None,
            store_id=actor.store_id if actor else None,
        )
    )


def search(
    session: Session,
    user_id: uuid.UUID | None,
    action: str | None,
    entity: str | None,
    date_from: datetime | None,
    date_to: datetime | None,
    after_id: uuid.UUID | None,
    limit: int,
) -> list[AuditLog]:
    stmt = select(AuditLog)
    if user_id:
        stmt = stmt.where(AuditLog.user_id == user_id)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if entity:
        stmt = stmt.where(AuditLog.entity == entity)
    if date_from:
        stmt = stmt.where(AuditLog.at >= date_from)
    if date_to:
        stmt = stmt.where(AuditLog.at < date_to)
    if after_id:
        stmt = stmt.where(AuditLog.id < after_id)
    return list(session.scalars(stmt.order_by(AuditLog.id.desc()).limit(limit)))


def dumps(value: Any) -> str:
    return json.dumps(_jsonable(value))
