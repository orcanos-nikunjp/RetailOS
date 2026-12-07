"""Day open and close with cash count (POS-14, a Should item kept small)."""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.pos.infrastructure.models import CashSession, CreditNote, Invoice, Payment
from app.modules.users.application import audit
from app.shared.kernel.actor import Actor
from app.shared.kernel.errors import DomainError, NotFound
from app.shared.kernel.ids import utcnow
from app.shared.kernel.money import money


def open_session(session: Session, actor: Actor, opening_cash: Decimal) -> CashSession:
    if session.scalar(
        select(CashSession.id).where(CashSession.user_id == actor.user_id, CashSession.closed_at.is_(None))
    ):
        raise DomainError("You already have an open cash session", code="CASH_SESSION_OPEN")
    cs = CashSession(
        store_id=actor.store_id,
        user_id=actor.user_id,
        opening_cash=money(opening_cash),
        created_by=actor.user_id,
    )
    session.add(cs)
    session.flush()
    audit.record(session, actor, "open", "cash_session", cs.id, after={"opening_cash": cs.opening_cash})
    return cs


def close_session(session: Session, actor: Actor, session_id: uuid.UUID, counted_cash: Decimal) -> CashSession:
    cs = session.get(CashSession, session_id)
    if cs is None or cs.user_id != actor.user_id:
        raise NotFound("Cash session not found", code="CASH_SESSION_NOT_FOUND")
    if cs.closed_at:
        raise DomainError("Cash session already closed", code="CASH_SESSION_CLOSED")
    cash_in = (
        session.scalar(
            select(func.coalesce(func.sum(Payment.amount), 0))
            .join(Invoice, Invoice.id == Payment.invoice_id)
            .where(
                Invoice.cashier_id == actor.user_id,
                Invoice.status == "PAID",
                Payment.mode == "CASH",
                Invoice.paid_at >= cs.opened_at,
            )
        )
        or 0
    )
    cash_out = (
        session.scalar(
            select(func.coalesce(func.sum(CreditNote.total), 0)).where(
                CreditNote.created_by == actor.user_id,
                CreditNote.refund_mode == "CASH",
                CreditNote.created_at >= cs.opened_at,
            )
        )
        or 0
    )
    cs.expected_cash = money(Decimal(cs.opening_cash) + Decimal(cash_in) - Decimal(cash_out))
    cs.counted_cash = money(counted_cash)
    cs.difference = cs.counted_cash - cs.expected_cash
    cs.closed_at = utcnow()
    audit.record(
        session,
        actor,
        "close",
        "cash_session",
        cs.id,
        after={"expected": cs.expected_cash, "counted": cs.counted_cash, "difference": cs.difference},
    )
    return cs
