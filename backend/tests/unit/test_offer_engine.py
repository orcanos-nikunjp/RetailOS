"""Offer engine and stacking (OFF-01..07)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from app.modules.offers.domain.engine import (
    CartItem,
    EvalContext,
    Offer,
    OfferType,
    Scope,
    Validity,
    evaluate,
    validate_offer,
)
from app.shared.kernel.errors import DomainError

NOW = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
DEPT = uuid.uuid4()
CAT = uuid.uuid4()
OTHER = uuid.uuid4()


def item(price: str, qty: str = "1", dept: uuid.UUID = DEPT, brand: str = "Acme") -> CartItem:
    return CartItem(uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), dept, (CAT, dept), brand, D(qty), D(price))


def offer(type_: OfferType, params: dict, **kw) -> Offer:
    return Offer(uuid.uuid4(), kw.pop("name", type_.value), type_, params, **kw)


def ctx(**kw) -> EvalContext:
    return EvalContext(NOW, **kw)


pytestmark = pytest.mark.req("OFF-01")


def test_percent_offer():
    a = item("1000")
    r = evaluate([offer(OfferType.PERCENT, {"percent": 10})], [a], ctx())
    assert r.total == D("100.00")
    assert r.line_discount(a.line_id) == D("100.00")


def test_flat_per_unit_capped_at_line():
    a = item("100", qty="2")
    r = evaluate([offer(OfferType.FLAT, {"amount": 80})], [a], ctx())
    assert r.total == D("160.00")


def test_buy_2_get_1_cheapest_free():
    a, b, c = item("1000"), item("800"), item("500")
    r = evaluate([offer(OfferType.BUY_X_GET_Y, {"buy_qty": 2, "get_qty": 1})], [a, b, c], ctx())
    assert r.total == D("500.00")
    assert r.line_discount(c.line_id) == D("500.00")


def test_buy_n_for_price():
    a = item("400", qty="3")
    r = evaluate([offer(OfferType.BUY_N_FOR_PRICE, {"bundle_qty": 3, "bundle_price": 999})], [a], ctx())
    assert r.total == D("201.00")


def test_spend_x_get_y_bill_level():
    a, b = item("1500"), item("700")
    r = evaluate([offer(OfferType.SPEND_X_GET_Y, {"min_spend": 2000, "amount": 200})], [a, b], ctx())
    assert r.total == D("200.00")
    assert r.line_discount(a.line_id) + r.line_discount(b.line_id) == D("200.00")


def test_spend_threshold_not_met():
    r = evaluate([offer(OfferType.SPEND_X_GET_Y, {"min_spend": 2000, "amount": 200})], [item("1000")], ctx())
    assert r.total == 0


def test_free_gift():
    gift = uuid.uuid4()
    r = evaluate([offer(OfferType.FREE_GIFT, {"min_spend": 1000, "gift_variant_id": str(gift)})], [item("1200")], ctx())
    assert r.gifts and r.gifts[0][1] == gift


@pytest.mark.req("OFF-05")
def test_best_non_stackable_offer_wins():
    a = item("1000")
    small = offer(OfferType.PERCENT, {"percent": 10}, name="small")
    big = offer(OfferType.PERCENT, {"percent": 20}, name="big")
    r = evaluate([small, big], [a], ctx())
    assert [x.name for x in r.applied] == ["big"]


@pytest.mark.req("OFF-05")
def test_stackable_offers_apply_on_reduced_amount():
    a = item("1000")
    o1 = offer(OfferType.PERCENT, {"percent": 10}, stackable=True, name="o1")
    o2 = offer(OfferType.PERCENT, {"percent": 10}, stackable=True, name="o2")
    r = evaluate([o1, o2], [a], ctx())
    assert r.total == D("190.00")


@pytest.mark.req("OFF-05")
def test_bill_offer_skipped_when_lines_locked_by_exclusive_offer():
    a = item("3000")
    item_off = offer(OfferType.PERCENT, {"percent": 10})
    bill_off = offer(OfferType.SPEND_X_GET_Y, {"min_spend": 1000, "amount": 100})
    r = evaluate([item_off, bill_off], [a], ctx())
    assert len(r.applied) == 1 and r.total == D("300.00")


@pytest.mark.req("OFF-02")
def test_scope_department_and_brand():
    a, b = item("1000"), item("1000", dept=OTHER, brand="Zed")
    r = evaluate(
        [offer(OfferType.PERCENT, {"percent": 10}, scope=Scope("department", frozenset({str(DEPT)})))],
        [a, b],
        ctx(),
    )
    assert r.line_discount(b.line_id) == 0 and r.total == D("100.00")
    r = evaluate([offer(OfferType.PERCENT, {"percent": 10}, scope=Scope("brand", frozenset({"zed"})))], [a, b], ctx())
    assert r.line_discount(a.line_id) == 0


@pytest.mark.req("OFF-03")
def test_validity_window_and_days():
    o = offer(OfferType.PERCENT, {"percent": 10}, validity=Validity(starts_at=NOW + timedelta(days=1)))
    assert evaluate([o], [item("100")], ctx()).total == 0
    o = offer(
        OfferType.PERCENT,
        {"percent": 10},
        validity=Validity(days_of_week=frozenset({(NOW.weekday() + 1) % 7})),
    )
    assert evaluate([o], [item("100")], ctx()).total == 0


@pytest.mark.req("OFF-04")
def test_coupon_required():
    o = offer(OfferType.PERCENT, {"percent": 10}, requires_coupon=True)
    assert evaluate([o], [item("100")], ctx()).total == 0
    assert evaluate([o], [item("100")], ctx(coupon_offer_ids=frozenset({o.id}))).total == D("10.00")


@pytest.mark.req("OFF-06")
def test_segment_and_per_customer_limit():
    seg = uuid.uuid4()
    o = offer(
        OfferType.PERCENT,
        {"percent": 10},
        segment_ids=frozenset({seg}),
        validity=Validity(max_uses_per_customer=1),
    )
    assert evaluate([o], [item("100")], ctx()).total == 0
    assert evaluate([o], [item("100")], ctx(customer_segment_ids=frozenset({seg}))).total == D("10.00")
    assert (
        evaluate([o], [item("100")], ctx(customer_segment_ids=frozenset({seg}), uses_by_customer={o.id: 1})).total == 0
    )


def test_min_bill_value():
    o = offer(OfferType.PERCENT, {"percent": 10}, validity=Validity(min_bill_value=D("500")))
    assert evaluate([o], [item("400")], ctx()).total == 0


def test_manual_discount_applied_before_offers():
    a = CartItem(uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), DEPT, (CAT,), None, D("1"), D("1000"), D("100"))
    assert evaluate([offer(OfferType.PERCENT, {"percent": 10})], [a], ctx()).total == D("90.00")


@pytest.mark.parametrize(
    "type_,params",
    [
        (OfferType.PERCENT, {"percent": 0}),
        (OfferType.PERCENT, {"percent": 150}),
        (OfferType.FLAT, {"amount": 0}),
        (OfferType.BUY_X_GET_Y, {"buy_qty": 0, "get_qty": 1}),
        (OfferType.BUY_N_FOR_PRICE, {"bundle_qty": 1}),
        (OfferType.SPEND_X_GET_Y, {"min_spend": 100}),
        (OfferType.FREE_GIFT, {"min_spend": 100}),
    ],
)
def test_invalid_offers(type_, params):
    with pytest.raises(DomainError):
        validate_offer(offer(type_, params))
