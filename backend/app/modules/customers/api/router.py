from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Response
from pydantic import EmailStr, Field
from sqlalchemy.orm import Session

from app.modules.customers.application import services as svc
from app.modules.customers.infrastructure.models import Customer
from app.modules.users.api.deps import current_actor, require
from app.shared.api.http import RateLimiter
from app.shared.api.schemas import ApiModel, MoneyStr, Page, clamp_limit, decode_cursor, encode_cursor
from app.shared.db.base import get_session
from app.shared.kernel.actor import Actor, Perm

router = APIRouter(tags=["customers"])
public_router = APIRouter(tags=["public"])

otp_limiter = RateLimiter(10, 60)
register_limiter = RateLimiter(10, 60)


class ProfileFields(ApiModel):
    email: EmailStr | None = None
    birthday: date | None = None
    anniversary: date | None = None
    gender: Literal["female", "male", "other"] | None = None
    state_code: str | None = Field(default=None, pattern=r"^\d{2}$")
    gstin: str | None = Field(default=None, min_length=15, max_length=15)
    preferences: dict[str, Any] | None = None


class ConsentState(ApiModel):
    granted: bool
    at: datetime | None
    source: str | None


class CustomerSummary(ApiModel):
    id: uuid.UUID
    name: str
    mobile: str | None
    loyalty_points: int
    store_credit: MoneyStr
    visits: int
    last_visit_at: datetime | None


class CustomerOut(CustomerSummary):
    email: str | None
    birthday: date | None
    anniversary: date | None
    gender: str | None
    state_code: str | None
    gstin: str | None
    preferences: dict[str, Any]
    mobile_verified: bool
    source: str
    total_spend: MoneyStr
    anonymised_at: datetime | None
    consents: dict[str, ConsentState] = {}


class QuickAddIn(ApiModel):
    name: str = Field(min_length=1, max_length=120)
    mobile: str = Field(min_length=10, max_length=15)
    consent_invoice_whatsapp: bool = False


class CustomerPatch(ProfileFields):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    consent_invoice_whatsapp: bool | None = None
    consent_promotions: bool | None = None


class OtpIn(ApiModel):
    mobile: str = Field(min_length=10, max_length=15)


class RegisterIn(ProfileFields):
    mobile: str = Field(min_length=10, max_length=15)
    otp: str = Field(pattern=r"^\d{6}$")
    name: str = Field(min_length=1, max_length=120)
    consent_invoice_whatsapp: bool = False
    consent_promotions: bool = False


class SegmentIn(ApiModel):
    name: str = Field(min_length=1, max_length=80)
    rules: dict[str, Any]


class SegmentOut(SegmentIn):
    id: uuid.UUID


def detail(session: Session, c: Customer) -> CustomerOut:
    data = CustomerOut.model_validate(c)
    data.consents = {k: ConsentState(**v) for k, v in svc.current_consent(session, c.id).items()}
    return data


@router.get("/customers", response_model=Page[CustomerSummary])
def search(
    q: str | None = None,
    limit: int = 50,
    cursor: str | None = None,
    _: Actor = Depends(require(Perm.POS_BILL)),
    session: Session = Depends(get_session, scope="function"),
) -> Page[CustomerSummary]:
    """Find a customer by mobile or name at the counter (CUS-04)."""
    limit = clamp_limit(limit)
    rows = svc.search(session, q, decode_cursor(cursor), limit + 1)
    return Page[CustomerSummary](
        items=[CustomerSummary.model_validate(r) for r in rows[:limit]],
        next_cursor=encode_cursor(rows[limit - 1].id) if len(rows) > limit else None,
    )


@router.post("/customers", response_model=CustomerOut, status_code=201)
def quick_add(
    body: QuickAddIn,
    actor: Actor = Depends(require(Perm.POS_BILL)),
    session: Session = Depends(get_session, scope="function"),
) -> CustomerOut:
    return detail(session, svc.quick_add(session, actor, body.name, body.mobile, body.consent_invoice_whatsapp))


@router.get("/customers/{customer_id}", response_model=CustomerOut)
def get_customer(
    customer_id: uuid.UUID,
    _: Actor = Depends(require(Perm.CUSTOMERS_VIEW)),
    session: Session = Depends(get_session, scope="function"),
) -> CustomerOut:
    return detail(session, svc.get_customer(session, customer_id))


@router.patch("/customers/{customer_id}", response_model=CustomerOut)
def update_customer(
    customer_id: uuid.UUID,
    body: CustomerPatch,
    actor: Actor = Depends(require(Perm.CUSTOMERS_VIEW)),
    session: Session = Depends(get_session, scope="function"),
) -> CustomerOut:
    return detail(session, svc.update_customer(session, actor, customer_id, body.model_dump(exclude_unset=True)))


@router.post("/customers/{customer_id}:export")
def export(
    customer_id: uuid.UUID,
    actor: Actor = Depends(require(Perm.CUSTOMERS_PRIVACY)),
    session: Session = Depends(get_session, scope="function"),
) -> dict[str, Any]:
    """Personal data export for a data-access request (CUS-07)."""
    return svc.export_personal_data(session, actor, customer_id)


@router.post("/customers/{customer_id}:anonymise", status_code=204)
def anonymise(
    customer_id: uuid.UUID,
    actor: Actor = Depends(require(Perm.CUSTOMERS_PRIVACY)),
    session: Session = Depends(get_session, scope="function"),
) -> Response:
    svc.anonymise(session, actor, customer_id)
    return Response(status_code=204)


@router.get("/segments", response_model=list[SegmentOut])
def list_segments(
    _: Actor = Depends(current_actor), session: Session = Depends(get_session, scope="function")
) -> list[Any]:
    return svc.list_segments(session)


@router.post("/segments", response_model=SegmentOut, status_code=201)
def create_segment(
    body: SegmentIn,
    actor: Actor = Depends(require(Perm.PROMOTIONS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> Any:
    return svc.create_segment(session, actor, body.name, body.rules)


@router.get("/segments/{segment_id}/members", response_model=list[CustomerSummary])
def segment_members(
    segment_id: uuid.UUID,
    _: Actor = Depends(require(Perm.PROMOTIONS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> list[Any]:
    return svc.segment_members(session, segment_id)


# ---------- public self-registration (tablet / QR) ----------


@public_router.post("/public/customer-registration/otp", status_code=202, dependencies=[Depends(otp_limiter)])
def request_otp(body: OtpIn, session: Session = Depends(get_session, scope="function")) -> dict[str, str]:
    svc.request_otp(session, body.mobile)
    return {"status": "SENT"}


@public_router.post("/public/customer-registration", status_code=201, dependencies=[Depends(register_limiter)])
def register(body: RegisterIn, session: Session = Depends(get_session, scope="function")) -> dict[str, Any]:
    c = svc.self_register(session, body.model_dump())
    # Only a thank-you: never echo personal data back to a public endpoint.
    return {"status": "REGISTERED", "name": c.name}
