"""Campaign use cases (PRM-01..05): create, schedule, run to consenting customers only, results."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.customers.application import services as customers
from app.modules.customers.domain.rules import PURPOSE_PROMO
from app.modules.messaging.application import services as messaging
from app.modules.messaging.domain.gateway import Category
from app.modules.offers.application import services as offers
from app.modules.promotions.infrastructure.models import Campaign, CampaignRecipient
from app.modules.users.application import audit
from app.shared.kernel.actor import Actor
from app.shared.kernel.errors import DomainError, NotFound
from app.shared.kernel.ids import utcnow

KINDS = {"MANUAL", "BIRTHDAY", "ANNIVERSARY", "WINBACK"}
FIELDS = ["name", "kind", "audience_segment_id", "template", "message_text", "offer_id", "winback_days"]


def get_campaign(session: Session, campaign_id: uuid.UUID) -> Campaign:
    c = session.get(Campaign, campaign_id)
    if c is None:
        raise NotFound("Campaign not found", code="CAMPAIGN_NOT_FOUND")
    return c


def create(session: Session, actor: Actor, data: dict[str, Any]) -> Campaign:
    if data.get("kind", "MANUAL") not in KINDS:
        raise DomainError("Unknown campaign kind", code="INVALID_CAMPAIGN")
    if data.get("kind") == "WINBACK" and not data.get("winback_days"):
        raise DomainError("Set the number of days without a visit", code="INVALID_CAMPAIGN")
    if data.get("offer_id"):
        offers.get_offer(session, data["offer_id"])
    c = Campaign(created_by=actor.user_id, **{k: data.get(k) for k in FIELDS if k in data})
    c.kind = data.get("kind") or "MANUAL"
    session.add(c)
    session.flush()
    audit.record(session, actor, "create", "campaign", c.id, after=audit.snapshot(c, FIELDS))
    return c


def schedule(session: Session, actor: Actor, campaign_id: uuid.UUID, at: datetime | None) -> Campaign:
    """Admin approves the message by scheduling it. Automatic kinds become ACTIVE and run daily."""
    c = get_campaign(session, campaign_id)
    if c.status not in ("DRAFT", "SCHEDULED"):
        raise DomainError("Only draft campaigns can be scheduled", code="CAMPAIGN_LOCKED")
    if not c.message_text.strip():
        raise DomainError("Write or approve the message first", code="MESSAGE_REQUIRED")
    if c.kind == "MANUAL":
        c.scheduled_at, c.status = at or utcnow(), "SCHEDULED"
    else:
        c.status = "ACTIVE"
    audit.record(session, actor, "schedule", "campaign", c.id, after={"status": c.status, "at": c.scheduled_at})
    return c


def cancel(session: Session, actor: Actor, campaign_id: uuid.UUID) -> Campaign:
    c = get_campaign(session, campaign_id)
    c.status = "CANCELLED"
    audit.record(session, actor, "cancel", "campaign", c.id)
    return c


def _audience(session: Session, c: Campaign, now: datetime) -> list[Any]:
    if c.audience_segment_id:
        pool = customers.segment_members(session, c.audience_segment_id)
    else:
        pool = customers.active_customers(session)
    today = now.date()
    if c.kind == "BIRTHDAY":
        pool = [p for p in pool if p.birthday and (p.birthday.month, p.birthday.day) == (today.month, today.day)]
    elif c.kind == "ANNIVERSARY":
        pool = [
            p for p in pool if p.anniversary and (p.anniversary.month, p.anniversary.day) == (today.month, today.day)
        ]
    elif c.kind == "WINBACK":
        cutoff = now - timedelta(days=c.winback_days or 60)
        pool = [p for p in pool if p.last_visit_at and p.last_visit_at < cutoff]
    # Only customers with promotional consent ever receive campaigns (PRM-03).
    return [p for p in pool if p.mobile and customers.has_consent(session, p.id, PURPOSE_PROMO)]


def _period(c: Campaign, now: datetime) -> str:
    if c.kind in ("BIRTHDAY", "ANNIVERSARY"):
        return str(now.year)
    if c.kind == "WINBACK":
        return f"{now:%Y-%m}"
    return "once"


def run(session: Session, c: Campaign, now: datetime | None = None) -> int:
    now = now or utcnow()
    period = _period(c, now)
    already = set(
        session.scalars(
            select(CampaignRecipient.customer_id).where(
                CampaignRecipient.campaign_id == c.id, CampaignRecipient.period == period
            )
        )
    )
    audience = [p for p in _audience(session, c, now) if p.id not in already]
    coupons = (
        offers.generate_coupons(session, _system_actor(c), c.offer_id, len(audience), "C", 1, c.id)
        if c.offer_id and audience
        else []
    )
    for i, cust in enumerate(audience):
        code = coupons[i].code if coupons else ""
        params = [cust.name, c.message_text] + ([code] if code else [])
        msg = messaging.enqueue(
            session,
            to_mobile=cust.mobile or "",
            category=Category.MARKETING,
            template=c.template,
            params=params,
            customer_id=cust.id,
            media_key=c.media_key,
            ref_type="campaign",
            ref_id=c.id,
        )
        session.add(
            CampaignRecipient(
                campaign_id=c.id,
                customer_id=cust.id,
                period=period,
                message_id=msg.id,
                coupon_code=code or None,
            )
        )
    if c.kind == "MANUAL":
        c.status, c.started_at, c.finished_at = "DONE", c.started_at or now, now
    session.flush()
    return len(audience)


def _system_actor(c: Campaign) -> Actor:
    return Actor(user_id=c.created_by or uuid.UUID(int=0), username="system", store_id=uuid.UUID(int=0), role="System")


def run_due(session: Session, now: datetime | None = None) -> int:
    """Worker tick: start scheduled campaigns and the daily automatic ones."""
    now = now or utcnow()
    total = 0
    due = session.scalars(
        select(Campaign)
        .where(((Campaign.status == "SCHEDULED") & (Campaign.scheduled_at <= now)) | (Campaign.status == "ACTIVE"))
        .with_for_update(skip_locked=True)
    ).all()
    for c in due:
        total += run(session, c, now)
    return total


def results(session: Session, campaign_id: uuid.UUID) -> dict[str, Any]:
    c = get_campaign(session, campaign_id)
    status_counts = messaging.stats_for_ref(session, [c.id])
    recipients = session.scalar(select(CampaignRecipient.id).where(CampaignRecipient.campaign_id == c.id).limit(1))
    delivered = status_counts.get("DELIVERED", 0) + status_counts.get("READ", 0)
    sent = delivered + status_counts.get("SENT", 0)
    return {
        "campaignId": str(c.id),
        "status": c.status,
        "hasRecipients": recipients is not None,
        "queued": status_counts.get("QUEUED", 0),
        "sent": sent,
        "delivered": delivered,
        "read": status_counts.get("READ", 0),
        "failed": status_counts.get("FAILED", 0),
        "cancelled": status_counts.get("CANCELLED", 0),
        **offers.campaign_coupon_stats(session, c.id),
    }


def list_campaigns(session: Session) -> list[Campaign]:
    return list(session.scalars(select(Campaign).order_by(Campaign.id.desc()).limit(100)))
