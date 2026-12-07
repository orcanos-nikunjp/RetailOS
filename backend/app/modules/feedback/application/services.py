"""Feedback use cases (FDB-01..05)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.customers.application import services as customers
from app.modules.feedback.domain.rules import ASPECTS, is_low, validate_ratings
from app.modules.feedback.infrastructure.models import Feedback
from app.modules.messaging.application import services as messaging
from app.modules.messaging.domain.gateway import Category
from app.modules.pos.application.queries import invoice_exists
from app.modules.users.application import audit
from app.shared.auth.security import decode_token
from app.shared.kernel.actor import Actor
from app.shared.kernel.errors import Conflict, DomainError, NotFound
from app.shared.kernel.ids import utcnow


def submit_public(session: Session, token: str, ratings: dict[str, int], comment: str | None) -> Feedback:
    """Customer form opened from the invoice QR or WhatsApp link; token is signed and single-use (FDB-01/02)."""
    payload = decode_token(token, "feedback")
    invoice = invoice_exists(session, uuid.UUID(payload["sub"]))
    if invoice is None or invoice.status != "PAID":
        raise NotFound("This feedback link is not valid", code="FEEDBACK_LINK_INVALID")
    if session.scalar(select(Feedback.id).where(Feedback.invoice_id == invoice.id)):
        raise Conflict("Feedback for this bill was already received. Thank you!", code="FEEDBACK_EXISTS")
    clean = validate_ratings(ratings)
    fb = Feedback(
        store_id=invoice.store_id,
        invoice_id=invoice.id,
        customer_id=invoice.customer_id,
        ratings=clean,
        comment=(comment or "").strip()[:2000] or None,
        low_rating=is_low(clean),
    )
    session.add(fb)
    session.flush()
    return fb


def list_feedback(
    session: Session, low_only: bool, status: str | None, after_id: uuid.UUID | None, limit: int
) -> list[Feedback]:
    stmt = select(Feedback)
    if low_only:
        stmt = stmt.where(Feedback.low_rating.is_(True))
    if status:
        stmt = stmt.where(Feedback.status == status)
    if after_id:
        stmt = stmt.where(Feedback.id < after_id)
    return list(session.scalars(stmt.order_by(Feedback.id.desc()).limit(limit)))


def reply(session: Session, actor: Actor, feedback_id: uuid.UUID, text: str, resolve: bool) -> Feedback:
    """Reply goes to the customer on WhatsApp when we have their number (FDB-04)."""
    fb = session.get(Feedback, feedback_id)
    if fb is None:
        raise NotFound("Feedback not found", code="FEEDBACK_NOT_FOUND")
    text = text.strip()
    if text:
        fb.reply, fb.replied_by, fb.replied_at = text[:1000], actor.username, utcnow()
        if fb.customer_id:
            try:
                customer = customers.get_customer(session, fb.customer_id)
            except NotFound:
                customer = None
            if customer and customer.mobile:
                messaging.enqueue(
                    session,
                    to_mobile=customer.mobile,
                    category=Category.SERVICE,
                    template="feedback_reply",
                    params=[customer.name, text[:900]],
                    customer_id=customer.id,
                    ref_type="feedback",
                    ref_id=fb.id,
                )
    if resolve:
        fb.status = "RESOLVED"
    if not text and not resolve:
        raise DomainError("Write a reply or mark it resolved", code="EMPTY_REPLY")
    audit.record(session, actor, "reply", "feedback", fb.id, after={"resolved": resolve, "replied": bool(text)})
    return fb


def summary(session: Session, date_from: datetime | None, date_to: datetime | None) -> dict[str, Any]:
    stmt = select(Feedback)
    if date_from:
        stmt = stmt.where(Feedback.created_at >= date_from)
    if date_to:
        stmt = stmt.where(Feedback.created_at < date_to)
    rows = list(session.scalars(stmt))
    averages = {}
    for aspect in ASPECTS:
        vals = [r.ratings[aspect] for r in rows if aspect in r.ratings]
        averages[aspect] = f"{Decimal(sum(vals)) / len(vals):.2f}" if vals else None
    return {
        "count": len(rows),
        "lowRatings": sum(1 for r in rows if r.low_rating),
        "open": sum(1 for r in rows if r.status == "NEW"),
        "averages": averages,
        "comments": [r.comment for r in rows if r.comment][:200],
    }


def open_low_ratings(session: Session) -> int:
    return int(
        session.scalar(
            select(func.count()).select_from(Feedback).where(Feedback.low_rating.is_(True), Feedback.status == "NEW")
        )
        or 0
    )
