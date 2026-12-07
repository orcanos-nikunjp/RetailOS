"""Pricing, GST and rounding rules (POS-04, POS-05, NFR-08)."""

from __future__ import annotations

import uuid
from decimal import Decimal as D

import pytest

from app.modules.catalogue.domain.tax import TaxSlab, parse_slabs, resolve_rate, validate_rate
from app.modules.pos.domain.billing import (
    Discount,
    DiscountKind,
    LineInput,
    PaymentInput,
    calculate,
    exceeds_limit,
    prorate,
    validate_payments,
)
from app.modules.pos.domain.numbering import format_number
from app.shared.kernel.errors import DomainError
from app.shared.kernel.ids import financial_year
from app.shared.kernel.money import allocate, format_inr, money, round_to_rupee, taxable_from_inclusive

CLOTHING_SLABS = (TaxSlab(D("2500.00"), D("5")), TaxSlab(None, D("18")))


def line(price: str, qty: str = "1", rate: str = "5", slabs=(), discount: Discount | None = None) -> LineInput:
    return LineInput(uuid.uuid4(), D(qty), D(price), D(rate), tuple(slabs), discount)


class TestMoney:
    def test_float_is_rejected(self):
        with pytest.raises(TypeError):
            money(1.1)  # type: ignore[arg-type]

    def test_half_up_to_paise(self):
        assert money("2.345") == D("2.35")
        assert money("2.344") == D("2.34")

    def test_round_to_rupee(self):
        assert round_to_rupee(D("1349.50")) == D("1350.00")
        assert round_to_rupee(D("1349.49")) == D("1349.00")

    def test_allocate_keeps_total(self):
        shares = allocate(D("50"), [D("900"), D("500")])
        assert shares == [D("32.14"), D("17.86")]
        assert sum(shares) == D("50")

    def test_allocate_zero_weights(self):
        assert allocate(D("10"), [D("0"), D("0")]) == [D("0.00"), D("0.00")]

    def test_format_inr_indian_grouping(self):
        assert format_inr(D("123456.5")) == "1,23,456.50"
        assert format_inr(D("999")) == "999.00"

    def test_taxable_from_inclusive(self):
        assert taxable_from_inclusive(D("1050"), D("5")) == D("1000.00")


@pytest.mark.req("POS-05")
class TestGstSlabs:
    def test_up_to_2500_taxable_is_5_percent(self):
        assert resolve_rate(D("2625"), D("5"), CLOTHING_SLABS) == D("5")

    def test_above_2500_taxable_is_18_percent(self):
        assert resolve_rate(D("2700"), D("5"), CLOTHING_SLABS) == D("18")

    def test_no_slabs_uses_base_rate(self):
        assert resolve_rate(D("99999"), D("12"), ()) == D("12")

    def test_slab_applies_after_discount(self):
        # 2800 MRP shirt discounted to 2600: taxable 2476.19 -> 5%
        calc = calculate(
            [line("2800", slabs=CLOTHING_SLABS, discount=Discount(DiscountKind.AMOUNT, D("200")))],
            {},
            None,
            interstate=False,
        )
        assert calc.lines[0].gst_rate == D("5")

    def test_invalid_rate(self):
        with pytest.raises(DomainError):
            validate_rate(D("7"))

    def test_parse_slabs(self):
        assert (
            parse_slabs([{"max_taxable": "2500.00", "rate": "5"}, {"max_taxable": None, "rate": "18"}])
            == CLOTHING_SLABS
        )


@pytest.mark.req("POS-04")
class TestBillCalculation:
    def test_spec_acceptance_example(self):
        """1000 + 500, 10% offer on the first item, 50 off the bill -> 1350."""
        a, b = line("1000"), line("500")
        calc = calculate([a, b], {a.line_id: D("100")}, Discount(DiscountKind.AMOUNT, D("50")), interstate=False)
        assert calc.subtotal == D("1500")
        assert calc.offer_discount_total == D("100")
        assert calc.bill_discount_total == D("50.00")
        assert calc.grand_total == D("1350.00")
        assert calc.line(a.line_id).bill_discount == D("32.14")
        assert calc.taxable_total + calc.tax_total == calc.total_before_round

    def test_cgst_sgst_split_within_state(self):
        calc = calculate([line("1050")], {}, None, interstate=False)
        ln = calc.lines[0]
        assert (ln.taxable_value, ln.cgst, ln.sgst, ln.igst) == (D("1000.00"), D("25.00"), D("25.00"), D("0"))

    def test_igst_across_states(self):
        ln = calculate([line("1050")], {}, None, interstate=True).lines[0]
        assert (ln.cgst, ln.sgst, ln.igst) == (D("0"), D("0"), D("50.00"))

    def test_odd_paise_split(self):
        ln = calculate([line("100.01")], {}, None, interstate=False).lines[0]
        assert ln.cgst + ln.sgst == ln.tax
        assert abs(ln.cgst - ln.sgst) <= D("0.01")

    def test_round_off(self):
        calc = calculate([line("99.60")], {}, None, interstate=False)
        assert calc.grand_total == D("100.00")
        assert calc.round_off == D("0.40")

    def test_percent_line_discount(self):
        calc = calculate([line("1000", qty="2", discount=Discount(DiscountKind.PERCENT, D("10")))], {}, None, False)
        assert calc.line_discount_total == D("200.00")
        assert calc.grand_total == D("1800.00")

    def test_discount_cannot_exceed_line(self):
        with pytest.raises(DomainError):
            calculate([line("100", discount=Discount(DiscountKind.AMOUNT, D("150")))], {}, None, False)

    def test_percent_over_100_rejected(self):
        with pytest.raises(DomainError):
            Discount(DiscountKind.PERCENT, D("101")).amount_on(D("100"))

    def test_zero_quantity_rejected(self):
        with pytest.raises(DomainError):
            calculate([line("100", qty="0")], {}, None, False)

    def test_fractional_quantity_for_weight_items(self):
        calc = calculate([line("400", qty="0.750", rate="0")], {}, None, False)
        assert calc.grand_total == D("300.00")

    def test_hsn_tax_summary(self):
        a, b = line("1050"), line("2950", slabs=CLOTHING_SLABS)
        calc = calculate([a, b], {}, None, False, {a.line_id: "6205", b.line_id: "6205"})
        assert {(r.hsn, r.gst_rate) for r in calc.tax_summary} == {("6205", D("5")), ("6205", D("18"))}


@pytest.mark.req("USR-03")
def test_discount_limit():
    assert exceeds_limit(D("1000"), D("101"), D("10"))
    assert not exceeds_limit(D("1000"), D("100"), D("10"))
    assert not exceeds_limit(D("0"), D("0"), D("10"))


@pytest.mark.req("POS-06")
class TestPayments:
    def test_split_payment_must_match_total(self):
        assert validate_payments(
            [PaymentInput("CASH", D("500"), tendered=D("600")), PaymentInput("UPI", D("850"), "UTR123")],
            D("1350"),
        ) == D("100.00")

    def test_mismatch(self):
        with pytest.raises(DomainError) as e:
            validate_payments([PaymentInput("CASH", D("100"))], D("1350"))
        assert e.value.code == "PAYMENT_MISMATCH"

    def test_card_needs_reference(self):
        with pytest.raises(DomainError):
            validate_payments([PaymentInput("CARD", D("10"))], D("10"))

    def test_only_cash_tendered(self):
        with pytest.raises(DomainError):
            validate_payments([PaymentInput("UPI", D("10"), "x", tendered=D("20"))], D("10"))

    def test_unknown_mode(self):
        with pytest.raises(DomainError):
            validate_payments([PaymentInput("BITCOIN", D("10"))], D("10"))


@pytest.mark.req("POS-07")
def test_invoice_number_format_and_financial_year():
    from datetime import date

    assert format_number("INV", "26-27", 123) == "INV/26-27/000123"
    assert financial_year(date(2026, 4, 1)) == "26-27"
    assert financial_year(date(2026, 3, 31)) == "25-26"


@pytest.mark.req("POS-12")
def test_prorate_partial_return():
    assert prorate(D("867.86"), D("1"), D("2")) == D("433.93")
