from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from app.modules.customers.application.services import opt_out_by_mobile
from app.modules.customers.domain.rules import mask_mobile
from app.modules.messaging.application import services as svc
from app.modules.messaging.domain.gateway import GatewayError, verify_signature
from app.modules.users.api.deps import require
from app.shared.api.schemas import ApiModel, Page, clamp_limit, decode_cursor, encode_cursor
from app.shared.config.settings import get_settings
from app.shared.db.base import get_session
from app.shared.kernel.actor import Actor, Perm
from app.shared.kernel.errors import DomainError, Forbidden, ServiceUnavailable

router = APIRouter(tags=["messaging"])
public_router = APIRouter(tags=["public"])


class MessageOut(ApiModel):
    id: uuid.UUID
    customer_id: uuid.UUID | None
    to_mobile: str | None
    category: str
    template: str
    status: str
    error: str | None
    attempts: int
    ref_type: str | None
    ref_id: uuid.UUID | None
    created_at: datetime
    sent_at: datetime | None
    delivered_at: datetime | None
    read_at: datetime | None


@router.get("/messages", response_model=Page[MessageOut])
def list_messages(
    customer_id: uuid.UUID | None = None,
    status: str | None = None,
    ref_id: uuid.UUID | None = None,
    limit: int = 50,
    cursor: str | None = None,
    _: Actor = Depends(require(Perm.SETTINGS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> Page[MessageOut]:
    limit = clamp_limit(limit)
    rows = svc.list_messages(session, customer_id, status, ref_id, decode_cursor(cursor), limit + 1)
    items = []
    for r in rows[:limit]:
        item = MessageOut.model_validate(r)
        item.to_mobile = mask_mobile(r.to_mobile)
        items.append(item)
    return Page[MessageOut](items=items, next_cursor=encode_cursor(rows[limit - 1].id) if len(rows) > limit else None)


@router.get("/messages/queue-status")
def queue_status(
    _: Actor = Depends(require(Perm.SETTINGS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> dict[str, Any]:
    return svc.queue_status(session)


@router.get("/messages/templates")
def templates(
    _: Actor = Depends(require(Perm.PROMOTIONS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> list[dict[str, str]]:
    """Approved WhatsApp templates, used by the campaign editor (WHA-02)."""
    gateway = svc.resolve_gateway(session)
    if gateway is None:
        raise DomainError("WhatsApp is not configured in Settings > Integrations", code="WHATSAPP_NOT_CONFIGURED")
    try:
        return [
            {"name": t.name, "language": t.language, "category": t.category, "status": t.status}
            for t in gateway.list_templates()
        ]
    except GatewayError as exc:
        raise ServiceUnavailable(str(exc), code="WHATSAPP_UNAVAILABLE") from exc


def _app_secret(session: Session) -> str:
    from app.modules.settings.application.services import get_integration

    integ = get_integration(session, "whatsapp")
    configured = str((integ.config or {}).get("app_secret", "")) if integ else ""
    return configured or get_settings().whatsapp_app_secret


@public_router.get("/webhooks/whatsapp", response_class=PlainTextResponse)
def verify(
    mode: str = Query(alias="hub.mode"),
    token: str = Query(alias="hub.verify_token"),
    challenge: str = Query(alias="hub.challenge"),
) -> str:
    """Meta calls this once when the webhook URL is registered."""
    expected = get_settings().whatsapp_verify_token
    if mode != "subscribe" or not expected or token != expected:
        raise Forbidden("Verify token does not match", code="WEBHOOK_VERIFY_FAILED")
    return challenge


@public_router.post("/webhooks/whatsapp")
async def webhook(
    request: Request,
    x_hub_signature_256: str | None = Header(default=None),
    session: Session = Depends(get_session, scope="function"),
) -> dict[str, int]:
    """Delivery receipts and STOP replies. Unsigned or wrongly signed calls are rejected (WHA-03/05)."""
    body = await request.body()
    secret = _app_secret(session)
    if not verify_signature(secret, body, x_hub_signature_256):
        raise Forbidden("Invalid webhook signature", code="WEBHOOK_SIGNATURE_INVALID")
    try:
        payload = json.loads(body)
    except ValueError as exc:
        raise DomainError("Webhook body is not JSON", code="INVALID_WEBHOOK") from exc
    return svc.handle_webhook(session, payload, opt_out_by_mobile)
