"""Messaging use cases: enqueue, dispatch with retries/rate limit/quiet hours, webhooks, logs (WHA-01..07)."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.messaging.domain.gateway import (
    MAX_ATTEMPTS,
    STATUS_ORDER,
    Category,
    FakeMessagingGateway,
    GatewayError,
    Media,
    MessagingGateway,
    OutgoingMessage,
    Status,
    is_opt_out,
    next_allowed_send,
    parse_webhook,
    retry_delay,
)
from app.modules.messaging.infrastructure.models import Message
from app.modules.messaging.infrastructure.whatsapp_cloud import WhatsAppCloudGateway
from app.shared.kernel.ids import utcnow
from app.shared.storage import get_storage

_gateway_override: MessagingGateway | None = None
RATE_LIMIT_PER_TICK = 20  # stays well below Cloud API throughput limits


def set_gateway(gateway: MessagingGateway | None) -> None:
    """Tests install a FakeMessagingGateway here."""
    global _gateway_override
    _gateway_override = gateway


def resolve_gateway(session: Session) -> MessagingGateway | None:
    if _gateway_override is not None:
        return _gateway_override
    from app.modules.settings.application.services import get_integration, integration_secret

    integ = get_integration(session, "whatsapp")
    token = integration_secret(session, "whatsapp")
    if integ is None or not token:
        return None
    cfg = integ.config or {}
    if cfg.get("provider") == "fake":
        return FakeMessagingGateway()
    return WhatsAppCloudGateway(
        token, cfg.get("phone_number_id", ""), cfg.get("waba_id", ""), cfg.get("api_version", "v21.0")
    )


def enqueue(
    session: Session,
    *,
    to_mobile: str,
    category: Category,
    template: str,
    params: list[str],
    customer_id: uuid.UUID | None = None,
    media_key: str | None = None,
    media_name: str | None = None,
    ref_type: str | None = None,
    ref_id: uuid.UUID | None = None,
    language: str = "en",
) -> Message:
    msg = Message(
        customer_id=customer_id,
        to_mobile=to_mobile,
        category=category.value,
        template=template,
        language=language,
        payload={"params": params, "media_key": media_key, "media_name": media_name},
        ref_type=ref_type,
        ref_id=ref_id,
        next_attempt_at=next_allowed_send(utcnow(), category),
    )
    session.add(msg)
    session.flush()
    return msg


def _outgoing(msg: Message) -> OutgoingMessage:
    media = None
    key = msg.payload.get("media_key")
    if key:
        name = msg.payload.get("media_name") or key.rsplit("/", 1)[-1]
        mime = "application/pdf" if name.endswith(".pdf") else "image/jpeg"
        media = Media(name, get_storage().load(key), mime)
    return OutgoingMessage(msg.to_mobile, msg.template, msg.language, list(msg.payload.get("params", [])), media)


def dispatch_due(
    session: Session,
    now: datetime | None = None,
    limit: int = RATE_LIMIT_PER_TICK,
    consent_check: Callable[[Session, Message], bool] | None = None,
) -> int:
    """Send up to `limit` due messages. Called by the worker every few seconds."""
    now = now or utcnow()
    gateway = resolve_gateway(session)
    due = list(
        session.scalars(
            select(Message)
            .where(Message.status == Status.QUEUED.value, Message.next_attempt_at <= now)
            .order_by(Message.next_attempt_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
    )
    sent = 0
    for msg in due:
        allowed_at = next_allowed_send(now, Category(msg.category))
        if allowed_at > now:
            msg.next_attempt_at = allowed_at
            continue
        if consent_check and not consent_check(session, msg):
            msg.status, msg.error = Status.CANCELLED.value, "Customer withdrew consent"
            continue
        if gateway is None:
            _fail(msg, now, "WhatsApp is not configured in Settings > Integrations", retryable=True)
            continue
        msg.attempts += 1
        try:
            msg.provider_id = gateway.send(_outgoing(msg))
            msg.status, msg.sent_at, msg.error = Status.SENT.value, now, None
            sent += 1
        except GatewayError as exc:
            _fail(msg, now, str(exc), exc.retryable)
        except (OSError, ValueError) as exc:
            _fail(msg, now, f"Could not prepare message: {exc}", retryable=False)
    session.flush()
    return sent


def _fail(msg: Message, now: datetime, error: str, retryable: bool) -> None:
    msg.error = error[:1000]
    if not retryable or msg.attempts >= MAX_ATTEMPTS:
        msg.status = Status.FAILED.value
    else:
        msg.next_attempt_at = now + retry_delay(max(msg.attempts, 1))


def handle_webhook(
    session: Session, payload: dict[str, Any], on_opt_out: Callable[[Session, str], None]
) -> dict[str, int]:
    statuses, texts = parse_webhook(payload)
    updated = 0
    for st in statuses:
        msg = session.scalar(select(Message).where(Message.provider_id == st.provider_id))
        if msg is None:
            continue
        if st.status == Status.FAILED:
            msg.status, msg.error = Status.FAILED.value, st.error or "Failed at provider"
        elif msg.status in STATUS_ORDER and STATUS_ORDER.get(st.status, -1) > STATUS_ORDER[Status(msg.status)]:
            msg.status = st.status.value
            if st.status == Status.DELIVERED:
                msg.delivered_at = st.at or utcnow()
            if st.status == Status.READ:
                msg.read_at = st.at or utcnow()
                msg.delivered_at = msg.delivered_at or msg.read_at
        updated += 1
    opt_outs = 0
    for t in texts:
        if is_opt_out(t.text):
            on_opt_out(session, t.from_mobile)
            opt_outs += 1
    session.flush()
    return {"statuses": updated, "optOuts": opt_outs}


def list_messages(
    session: Session,
    customer_id: uuid.UUID | None,
    status: str | None,
    ref_id: uuid.UUID | None,
    after_id: uuid.UUID | None,
    limit: int,
) -> list[Message]:
    stmt = select(Message)
    if customer_id:
        stmt = stmt.where(Message.customer_id == customer_id)
    if status:
        stmt = stmt.where(Message.status == status)
    if ref_id:
        stmt = stmt.where(Message.ref_id == ref_id)
    if after_id:
        stmt = stmt.where(Message.id < after_id)
    return list(session.scalars(stmt.order_by(Message.id.desc()).limit(limit)))


def queue_status(session: Session) -> dict[str, Any]:
    counts = dict(session.execute(select(Message.status, func.count()).group_by(Message.status)).all())
    last_failures = session.scalars(
        select(Message).where(Message.status == Status.FAILED.value).order_by(Message.id.desc()).limit(5)
    ).all()
    return {
        "counts": {k: int(v) for k, v in counts.items()},
        "recentFailures": [{"id": str(m.id), "template": m.template, "error": m.error} for m in last_failures],
    }


def stats_for_ref(session: Session, ref_ids: list[uuid.UUID]) -> dict[str, int]:
    if not ref_ids:
        return {}
    rows = session.execute(
        select(Message.status, func.count()).where(Message.ref_id.in_(ref_ids)).group_by(Message.status)
    ).all()
    return {k: int(v) for k, v in rows}
