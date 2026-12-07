"""Read-side helpers other modules use instead of reading POS tables directly."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.pos.infrastructure.models import Invoice, InvoiceLine


def customer_purchase_stats(
    session: Session, customer_ids: list[uuid.UUID], since: datetime
) -> dict[uuid.UUID, tuple[Decimal, frozenset[str]]]:
    """Spend since a date and departments bought, per customer (for segments)."""
    if not customer_ids:
        return {}
    spend = dict(
        session.execute(
            select(Invoice.customer_id, func.sum(Invoice.grand_total))
            .where(Invoice.customer_id.in_(customer_ids), Invoice.status == "PAID", Invoice.paid_at >= since)
            .group_by(Invoice.customer_id)
        ).all()
    )
    depts: dict[uuid.UUID, set[str]] = {}
    for cid, dept in session.execute(
        select(Invoice.customer_id, InvoiceLine.department_id)
        .join(InvoiceLine, InvoiceLine.invoice_id == Invoice.id)
        .where(Invoice.customer_id.in_(customer_ids), Invoice.status == "PAID")
        .distinct()
    ):
        if cid is not None:
            depts.setdefault(cid, set()).add(str(dept))
    return {cid: (Decimal(spend.get(cid) or 0), frozenset(depts.get(cid, set()))) for cid in customer_ids}


def customer_invoices(session: Session, customer_id: uuid.UUID, limit: int = 50) -> list[Invoice]:
    return list(
        session.scalars(
            select(Invoice)
            .where(Invoice.customer_id == customer_id, Invoice.status.in_(("PAID", "CANCELLED")))
            .order_by(Invoice.paid_at.desc())
            .limit(limit)
        )
    )


def invoice_exists(session: Session, invoice_id: uuid.UUID) -> Invoice | None:
    return session.get(Invoice, invoice_id)
