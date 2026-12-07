"""Customer use cases: registration with OTP, consent, quick-add, profile, segments, data rights (CUS-01..07)."""

from __future__ import annotations

import hmac
import secrets
import uuid
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.modules.customers.domain.rules import (
    PURPOSE_INVOICE,
    PURPOSE_PROMO,
    PURPOSES,
    CustomerFacts,
    matches,
    normalize_mobile,
    validate_segment_rules,
)
from app.modules.customers.infrastructure.models import Consent, Customer, OtpChallenge, Segment
from app.modules.messaging.application import services as messaging
from app.modules.messaging.domain.gateway import Category
from app.modules.users.application import audit
from app.shared.config.settings import get_settings
from app.shared.kernel.actor import Actor
from app.shared.kernel.errors import Conflict, DomainError, NotFound, RateLimited
from app.shared.kernel.ids import utcnow
from app.shared.kernel.money import money

OTP_TTL = timedelta(minutes=10)
OTP_MAX_ATTEMPTS = 5
OTP_PER_HOUR = 3
PROFILE_FIELDS = ["name", "email", "birthday", "anniversary", "gender", "state_code", "gstin", "preferences"]


def _otp_digest(mobile: str, code: str) -> str:
    return hmac.new(get_settings().jwt_secret.encode(), f"{mobile}:{code}".encode(), sha256).hexdigest()


def active_customers(session: Session) -> list[Customer]:
    """Customers that have not been anonymised (campaign audiences)."""
    return list(session.scalars(select(Customer).where(Customer.anonymised_at.is_(None))))


def get_customer(session: Session, customer_id: uuid.UUID) -> Customer:
    c = session.get(Customer, customer_id)
    if c is None or c.anonymised_at is not None:
        raise NotFound("Customer not found", code="CUSTOMER_NOT_FOUND")
    return c


def find_by_mobile(session: Session, mobile: str) -> Customer | None:
    return session.scalar(select(Customer).where(Customer.mobile == normalize_mobile(mobile)))


# ---------- OTP ----------


def request_otp(session: Session, mobile_raw: str) -> None:
    mobile = normalize_mobile(mobile_raw)
    recent = session.scalars(
        select(OtpChallenge).where(
            OtpChallenge.mobile == mobile, OtpChallenge.created_at > utcnow() - timedelta(hours=1)
        )
    ).all()
    if len(recent) >= OTP_PER_HOUR:
        raise RateLimited("Too many OTP requests for this number; try again later", code="OTP_RATE_LIMITED")
    code = f"{secrets.randbelow(1_000_000):06d}"
    session.add(OtpChallenge(mobile=mobile, code_digest=_otp_digest(mobile, code), expires_at=utcnow() + OTP_TTL))
    messaging.enqueue(
        session,
        to_mobile=mobile,
        category=Category.AUTHENTICATION,
        template="otp_code",
        params=[code],
        ref_type="otp",
    )


def verify_otp(session: Session, mobile: str, code: str) -> None:
    challenge = session.scalar(
        select(OtpChallenge)
        .where(OtpChallenge.mobile == mobile, OtpChallenge.verified.is_(False))
        .order_by(OtpChallenge.created_at.desc())
        .limit(1)
        .with_for_update()
    )
    if challenge is None or challenge.expires_at < utcnow():
        raise DomainError("OTP expired; request a new one", code="OTP_EXPIRED")
    if challenge.attempts >= OTP_MAX_ATTEMPTS:
        raise DomainError("Too many wrong attempts; request a new OTP", code="OTP_LOCKED")
    challenge.attempts += 1
    if not hmac.compare_digest(challenge.code_digest, _otp_digest(mobile, code)):
        session.flush()
        raise DomainError("Wrong OTP", code="OTP_INVALID")
    challenge.verified = True


# ---------- consent ----------


def current_consent(session: Session, customer_id: uuid.UUID) -> dict[str, dict[str, Any]]:
    rows = session.scalars(select(Consent).where(Consent.customer_id == customer_id).order_by(Consent.at)).all()
    state: dict[str, dict[str, Any]] = {p: {"granted": False, "at": None, "source": None} for p in PURPOSES}
    for r in rows:
        state[r.purpose] = {"granted": r.granted, "at": r.at, "source": r.source}
    return state


def has_consent(session: Session, customer_id: uuid.UUID, purpose: str) -> bool:
    latest = session.scalar(
        select(Consent.granted)
        .where(Consent.customer_id == customer_id, Consent.purpose == purpose)
        .order_by(Consent.at.desc())
        .limit(1)
    )
    return bool(latest)


def set_consent(
    session: Session, actor: Actor | None, customer: Customer, purpose: str, granted: bool, source: str
) -> None:
    if purpose not in PURPOSES:
        raise DomainError("Unknown consent purpose", code="INVALID_CONSENT_PURPOSE")
    latest = session.scalar(
        select(Consent.granted)
        .where(Consent.customer_id == customer.id, Consent.purpose == purpose)
        .order_by(Consent.at.desc())
        .limit(1)
    )
    if latest is not None and latest == granted:
        return
    session.add(Consent(customer_id=customer.id, purpose=purpose, granted=granted, source=source))
    session.flush()
    audit.record(
        session,
        actor,
        "consent_" + ("granted" if granted else "withdrawn"),
        "customer",
        customer.id,
        after={"purpose": purpose, "source": source},
    )


def opt_out_by_mobile(session: Session, mobile: str) -> None:
    """WhatsApp STOP reply: withdraw every messaging consent immediately (WHA-05, CUS-03)."""
    try:
        customer = find_by_mobile(session, mobile)
    except DomainError:
        return
    if customer is None:
        return
    for purpose in (PURPOSE_PROMO, PURPOSE_INVOICE):
        set_consent(session, None, customer, purpose, False, "whatsapp_stop")


# ---------- registration and quick add ----------


def _apply_profile(customer: Customer, data: dict[str, Any]) -> None:
    for f in PROFILE_FIELDS:
        if f in data and data[f] is not None:
            setattr(customer, f, data[f])


def self_register(session: Session, data: dict[str, Any]) -> Customer:
    """Public form on a tablet or via QR: OTP verified, consents with timestamps (CUS-01..03)."""
    mobile = normalize_mobile(data["mobile"])
    verify_otp(session, mobile, data["otp"])
    customer = session.scalar(select(Customer).where(Customer.mobile == mobile))
    created = customer is None
    if customer is None:
        customer = Customer(mobile=mobile, name=data["name"], source="self")
        session.add(customer)
    _apply_profile(customer, data)
    customer.mobile_verified = True
    session.flush()
    set_consent(session, None, customer, PURPOSE_INVOICE, bool(data.get("consent_invoice_whatsapp")), "self_form")
    set_consent(session, None, customer, PURPOSE_PROMO, bool(data.get("consent_promotions")), "self_form")
    audit.record(session, None, "self_register" if created else "self_update", "customer", customer.id)
    return customer


def quick_add(session: Session, actor: Actor, name: str, mobile_raw: str, consent_invoice: bool = False) -> Customer:
    """Staff quick-add at billing with only name and mobile (CUS-04). One customer per mobile (CUS-02)."""
    mobile = normalize_mobile(mobile_raw)
    if session.scalar(select(Customer.id).where(Customer.mobile == mobile)):
        raise Conflict("A customer with this mobile already exists", code="CUSTOMER_EXISTS")
    customer = Customer(mobile=mobile, name=name, source="counter", created_by=actor.user_id)
    session.add(customer)
    session.flush()
    if consent_invoice:
        set_consent(session, actor, customer, PURPOSE_INVOICE, True, "counter_verbal")
    audit.record(session, actor, "create", "customer", customer.id, after={"name": name})
    return customer


def update_customer(session: Session, actor: Actor, customer_id: uuid.UUID, data: dict[str, Any]) -> Customer:
    customer = get_customer(session, customer_id)
    before = audit.snapshot(customer, PROFILE_FIELDS)
    _apply_profile(customer, data)
    customer.updated_by = actor.user_id
    for purpose, key in (
        (PURPOSE_INVOICE, "consent_invoice_whatsapp"),
        (PURPOSE_PROMO, "consent_promotions"),
    ):
        if data.get(key) is not None:
            set_consent(session, actor, customer, purpose, data[key], "staff")
    session.flush()
    audit.record(
        session,
        actor,
        "update",
        "customer",
        customer.id,
        before=before,
        after=audit.snapshot(customer, PROFILE_FIELDS),
    )
    return customer


def search(session: Session, q: str | None, after_id: uuid.UUID | None, limit: int) -> list[Customer]:
    stmt = select(Customer).where(Customer.anonymised_at.is_(None))
    if q:
        digits = "".join(ch for ch in q if ch.isdigit())
        conds = [Customer.name.ilike(f"%{q}%")]
        if len(digits) >= 4:
            conds.append(Customer.mobile.like(f"%{digits}%"))
        stmt = stmt.where(or_(*conds))
    if after_id:
        stmt = stmt.where(Customer.id < after_id)
    return list(session.scalars(stmt.order_by(Customer.id.desc()).limit(limit)))


# ---------- purchases, credit ----------


def record_purchase(session: Session, customer_id: uuid.UUID, amount: Decimal) -> None:
    c = get_customer(session, customer_id)
    c.total_spend = money(Decimal(c.total_spend) + amount)
    c.visits += 1
    c.last_visit_at = utcnow()


def reverse_purchase(session: Session, customer_id: uuid.UUID, amount: Decimal) -> None:
    c = session.get(Customer, customer_id)
    if c is not None:
        c.total_spend = money(max(Decimal(c.total_spend) - amount, Decimal("0")))


def change_store_credit(
    session: Session, actor: Actor | None, customer_id: uuid.UUID, delta: Decimal, reason: str
) -> Decimal:
    c = session.scalars(select(Customer).where(Customer.id == customer_id).with_for_update()).one_or_none()
    if c is None:
        raise NotFound("Customer not found", code="CUSTOMER_NOT_FOUND")
    new_balance = money(Decimal(c.store_credit) + delta)
    if new_balance < 0:
        raise DomainError(f"Store credit is only {c.store_credit}", code="INSUFFICIENT_STORE_CREDIT")
    before = c.store_credit
    c.store_credit = new_balance
    audit.record(
        session,
        actor,
        "store_credit",
        "customer",
        c.id,
        before={"store_credit": before},
        after={"store_credit": new_balance, "reason": reason},
    )
    return new_balance


# ---------- segments ----------


def create_segment(session: Session, actor: Actor, name: str, rules: dict[str, Any]) -> Segment:
    validate_segment_rules(rules)
    if session.scalar(select(Segment.id).where(Segment.name == name)):
        raise Conflict("A segment with this name exists", code="SEGMENT_EXISTS")
    seg = Segment(name=name, rules=rules, created_by=actor.user_id)
    session.add(seg)
    session.flush()
    audit.record(session, actor, "create", "segment", seg.id, after={"name": name, "rules": rules})
    return seg


def list_segments(session: Session) -> list[Segment]:
    return list(session.scalars(select(Segment).order_by(Segment.name)))


def _facts(session: Session, customers: list[Customer], rules: dict[str, Any]) -> dict[uuid.UUID, CustomerFacts]:
    from app.modules.pos.application.queries import customer_purchase_stats

    window = int(rules.get("spend_window_days", 180))
    stats = customer_purchase_stats(session, [c.id for c in customers], utcnow() - timedelta(days=window))
    return {
        c.id: CustomerFacts(
            c.birthday,
            c.anniversary,
            c.gender,
            c.last_visit_at,
            stats.get(c.id, (Decimal("0"), frozenset()))[0],
            stats.get(c.id, (Decimal("0"), frozenset()))[1],
        )
        for c in customers
    }


def segment_members(session: Session, segment_id: uuid.UUID, today: date | None = None) -> list[Customer]:
    seg = session.get(Segment, segment_id)
    if seg is None:
        raise NotFound("Segment not found", code="SEGMENT_NOT_FOUND")
    customers = list(session.scalars(select(Customer).where(Customer.anonymised_at.is_(None))))
    facts = _facts(session, customers, seg.rules)
    today = today or utcnow().date()
    return [c for c in customers if matches(seg.rules, facts[c.id], today)]


def segment_ids_for(session: Session, customer_id: uuid.UUID) -> set[uuid.UUID]:
    """Segments a customer belongs to (used to scope offers)."""
    customer = session.get(Customer, customer_id)
    if customer is None:
        return set()
    out = set()
    today = utcnow().date()
    for seg in list_segments(session):
        if matches(seg.rules, _facts(session, [customer], seg.rules)[customer.id], today):
            out.add(seg.id)
    return out


# ---------- data rights (DPDP) ----------


def export_personal_data(session: Session, actor: Actor, customer_id: uuid.UUID) -> dict[str, Any]:
    from app.modules.pos.application.queries import customer_invoices

    c = get_customer(session, customer_id)
    audit.record(session, actor, "export_personal_data", "customer", c.id)
    return {
        "customer": {
            "mobile": c.mobile,
            "name": c.name,
            "email": c.email,
            "birthday": c.birthday.isoformat() if c.birthday else None,
            "anniversary": c.anniversary.isoformat() if c.anniversary else None,
            "gender": c.gender,
            "preferences": c.preferences,
            "loyaltyPoints": c.loyalty_points,
            "storeCredit": str(c.store_credit),
            "createdAt": c.created_at.isoformat(),
        },
        "consents": [
            {"purpose": r.purpose, "granted": r.granted, "source": r.source, "at": r.at.isoformat()}
            for r in session.scalars(select(Consent).where(Consent.customer_id == c.id).order_by(Consent.at))
        ],
        "invoices": [
            {
                "number": i.number,
                "date": i.paid_at.isoformat() if i.paid_at else None,
                "total": str(i.grand_total),
            }
            for i in customer_invoices(session, c.id, limit=1000)
        ],
    }


def anonymise(session: Session, actor: Actor, customer_id: uuid.UUID) -> None:
    """Erase personal fields; invoices stay intact and point to an anonymous record (CUS-07)."""
    c = get_customer(session, customer_id)
    c.mobile = None
    c.name = "Anonymised customer"
    c.email = c.birthday = c.anniversary = c.gender = c.gstin = None
    c.preferences = {}
    c.anonymised_at = utcnow()
    for purpose in PURPOSES:
        session.add(Consent(customer_id=c.id, purpose=purpose, granted=False, source="erasure"))
    session.flush()
    audit.record(session, actor, "anonymise", "customer", c.id)
