from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Response
from pydantic import Field
from sqlalchemy.orm import Session

from app.modules.catalogue.application import services as catalogue
from app.modules.offers.application import services as svc
from app.modules.offers.domain.engine import CartItem
from app.modules.offers.infrastructure.models import OfferRow
from app.modules.users.api.deps import current_actor, require
from app.shared.api.http import check_if_match, set_etag
from app.shared.api.schemas import ApiModel, MoneyStr
from app.shared.db.base import get_session
from app.shared.kernel.actor import Actor, Perm
from app.shared.kernel.ids import new_id

router = APIRouter(tags=["offers"])

OfferTypeName = Literal["PERCENT", "FLAT", "BUY_X_GET_Y", "BUY_N_FOR_PRICE", "SPEND_X_GET_Y", "FREE_GIFT"]


class ScopeIn(ApiModel):
    kind: Literal["all", "department", "category", "brand", "items", "segment"] = "all"
    ids: list[str] = []


class OfferIn(ApiModel):
    name: str = Field(min_length=1, max_length=120)
    type: OfferTypeName
    rules: dict[str, Any] = {}
    scope: ScopeIn = ScopeIn()
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    days_of_week: list[int] = Field(default=[], description="0 = Monday … 6 = Sunday")
    min_bill_value: Decimal = Field(default=Decimal("0"), ge=0)
    max_uses_per_customer: int | None = Field(default=None, ge=1)
    priority: int = Field(default=100, ge=0, le=10000)
    stackable: bool = False
    requires_coupon: bool = False
    is_season_sale: bool = False
    is_active: bool = True


class OfferPatch(ApiModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    rules: dict[str, Any] | None = None
    scope: ScopeIn | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    days_of_week: list[int] | None = None
    min_bill_value: Decimal | None = Field(default=None, ge=0)
    max_uses_per_customer: int | None = Field(default=None, ge=1)
    priority: int | None = Field(default=None, ge=0, le=10000)
    stackable: bool | None = None
    requires_coupon: bool | None = None
    is_season_sale: bool | None = None
    is_active: bool | None = None


class OfferOut(ApiModel):
    id: uuid.UUID
    name: str
    type: str
    rules: dict[str, Any]
    scope: dict[str, Any]
    starts_at: datetime | None
    ends_at: datetime | None
    days_of_week: list[int]
    min_bill_value: MoneyStr
    max_uses_per_customer: int | None
    priority: int
    stackable: bool
    requires_coupon: bool
    is_season_sale: bool
    is_active: bool
    version: int


class CouponsIn(ApiModel):
    count: int = Field(ge=1, le=5000)
    prefix: str = Field(default="", max_length=10)
    max_uses: int | None = Field(default=1, ge=1)


class CouponOut(ApiModel):
    code: str
    max_uses: int | None
    used_count: int


class EvalLineIn(ApiModel):
    variant_id: uuid.UUID
    qty: Decimal = Field(gt=0)


class EvalIn(ApiModel):
    lines: list[EvalLineIn] = Field(min_length=1, max_length=500)
    customer_id: uuid.UUID | None = None
    coupon_codes: list[str] = []


class AppliedOut(ApiModel):
    offer_id: uuid.UUID
    name: str
    amount: MoneyStr
    gift_variant_id: uuid.UUID | None


class EvalOut(ApiModel):
    total_discount: MoneyStr
    applied: list[AppliedOut]


def _out(row: OfferRow, response: Response) -> OfferOut:
    set_etag(response, row.version)
    return OfferOut.model_validate(row)


def _data(body: OfferIn | OfferPatch) -> dict[str, Any]:
    data = body.model_dump(exclude_unset=True)
    if "scope" in data and data["scope"] is not None:
        data["scope"] = {"kind": data["scope"]["kind"], "ids": data["scope"].get("ids", [])}
    return data


@router.get("/offers", response_model=list[OfferOut])
def list_offers(
    active_only: bool = False,
    _: Actor = Depends(current_actor),
    session: Session = Depends(get_session, scope="function"),
) -> list[Any]:
    return svc.list_offers(session, active_only)


@router.post("/offers", response_model=OfferOut, status_code=201)
def create_offer(
    body: OfferIn,
    response: Response,
    actor: Actor = Depends(require(Perm.OFFERS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> OfferOut:
    data = body.model_dump()
    data["scope"] = body.scope.model_dump()
    return _out(svc.create_offer(session, actor, data), response)


@router.get("/offers/{offer_id}", response_model=OfferOut)
def get_offer(
    offer_id: uuid.UUID,
    response: Response,
    _: Actor = Depends(current_actor),
    session: Session = Depends(get_session, scope="function"),
) -> OfferOut:
    return _out(svc.get_offer(session, offer_id), response)


@router.patch("/offers/{offer_id}", response_model=OfferOut)
def update_offer(
    offer_id: uuid.UUID,
    body: OfferPatch,
    response: Response,
    if_match: str | None = Header(default=None),
    actor: Actor = Depends(require(Perm.OFFERS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> OfferOut:
    row = svc.get_offer(session, offer_id)
    check_if_match(if_match, row.version)
    row = svc.update_offer(session, actor, row, _data(body))
    session.flush()
    return _out(row, response)


@router.post("/offers/{offer_id}/coupons:generate", response_model=list[CouponOut], status_code=201)
def generate_coupons(
    offer_id: uuid.UUID,
    body: CouponsIn,
    actor: Actor = Depends(require(Perm.OFFERS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> list[Any]:
    return svc.generate_coupons(session, actor, offer_id, body.count, body.prefix, body.max_uses)


@router.post("/offers:evaluate", response_model=EvalOut)
def evaluate(
    body: EvalIn,
    _: Actor = Depends(require(Perm.POS_BILL)),
    session: Session = Depends(get_session, scope="function"),
) -> EvalOut:
    """Preview which offers a cart would get (used by the offer editor's test panel)."""
    cart = []
    for ln in body.lines:
        info = catalogue.variant_info(session, ln.variant_id)
        cart.append(
            CartItem(
                new_id(),
                info.variant_id,
                info.product_id,
                info.department_id,
                info.category_path,
                info.brand,
                ln.qty,
                info.selling_price,
            )
        )
    result = svc.evaluate_cart(session, cart, body.customer_id, body.coupon_codes)
    return EvalOut(
        total_discount=result.total,
        applied=[
            AppliedOut(offer_id=a.offer_id, name=a.name, amount=a.amount, gift_variant_id=a.gift_variant_id)
            for a in result.applied
        ],
    )
