"""Semantic layer plans, AI output contract, receipts and exports (RPT-04..07, INV-06, POS-08)."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal as D

import pytest

from app.modules.ai.domain.provider import (
    AIError,
    AIResult,
    budget_state,
    cost_usd,
    validate_description,
    with_one_retry,
)
from app.modules.pos.domain import receipt
from app.modules.pos.domain.receipt import DocLine, DocTax, InvoiceDoc, render_escpos
from app.modules.reports.domain.semantic import describe_layer, interpret, parse_plan
from app.modules.reports.infrastructure.exports import to_csv, to_xlsx
from app.modules.reports.infrastructure.query import build_sql
from app.shared.kernel.errors import DomainError

PLAN = {
    "source": "sales",
    "metrics": ["net_sales"],
    "dimensions": ["department"],
    "filters": [{"field": "department", "op": "eq", "value": "Men"}],
    "date_range": {"from": "2026-11-01", "to": "2026-11-30"},
    "sort": {"field": "net_sales", "direction": "desc"},
    "limit": 10,
    "chart": "bar",
    "title": "",
}


@pytest.mark.req("RPT-04")
class TestPlans:
    def test_valid_plan(self):
        p = parse_plan(PLAN)
        assert p.date_from == date(2026, 11, 1) and p.chart == "bar"
        assert "department" in interpret(p)

    @pytest.mark.parametrize(
        "bad",
        [
            {**PLAN, "source": "pos.invoice"},
            {**PLAN, "metrics": ["password_hash"]},
            {**PLAN, "dimensions": ["1; DROP TABLE x"]},
            {**PLAN, "filters": [{"field": "department", "op": "like", "value": "%"}]},
            {**PLAN, "date_range": {"from": "2026-12-01", "to": "2026-11-01"}},
            {**PLAN, "sort": {"field": "cost_price"}},
        ],
    )
    def test_rejects_anything_outside_the_layer(self, bad):
        with pytest.raises(DomainError):
            parse_plan(bad)

    @pytest.mark.req("RPT-05")
    def test_sql_is_parameterised_and_owner_scoped(self):
        store, owner = uuid.uuid4(), uuid.uuid4()
        sql, params = build_sql(parse_plan(PLAN), store, owner)
        assert "Men" not in sql and "Men" in params.values()
        assert "cashier_id" in sql and owner in params.values()
        assert "reports.v_sales_lines" in sql

    def test_layer_description_has_no_personal_fields(self):
        text = describe_layer().lower()
        assert "mobile" not in text and "email" not in text


@pytest.mark.req("INV-06")
class TestAiContract:
    GOOD = {
        "short_name": "Blue checked shirt",
        "description": "A crisp cotton-look checked shirt.",
        "attributes": {"colour": "Blue", "pattern": "Checked", "size": "L"},
        "tags": ["Casual"],
        "confidence": 0.9,
    }

    def test_size_and_price_are_dropped(self):
        out = validate_description(self.GOOD)
        assert "size" not in out["attributes"] and out["tags"] == ["casual"]

    def test_word_limit(self):
        with pytest.raises(AIError):
            validate_description({**self.GOOD, "description": "word " * 61})

    def test_retry_once_on_invalid_output(self):
        results = iter([AIResult({"bad": 1}, "m", 1, 1), AIResult(self.GOOD, "m", 1, 1)])
        data, _ = with_one_retry(lambda: next(results), validate_description)
        assert data["short_name"] == "Blue checked shirt"

    def test_budget(self):
        assert budget_state(D("8"), D("10")) == "WARNING"
        assert budget_state(D("10"), D("10")) == "EXCEEDED"
        assert cost_usd("claude-opus-5-5", 1_000_000, 0) == D("4.000000")


def _doc() -> InvoiceDoc:
    return InvoiceDoc(
        title="Tax Invoice",
        shop_name="Test Fashion",
        shop_address="MG Road",
        shop_phone="9876543210",
        gstin="24ABCDE1234F1Z5",
        number="INV/26-27/000001",
        date_text="06-12-2026 12:00",
        cashier="admin",
        customer_name=None,
        customer_gstin=None,
        lines=(
            DocLine(
                "Oxford Shirt",
                "M-SHT-00001-L-BLU",
                "6205",
                D("2"),
                D("1000.00"),
                D("200.00"),
                ("Season sale",),
                D("5"),
                D("1800.00"),
            ),
        ),
        taxes=(DocTax("6205", D("5"), D("1714.29"), D("42.86"), D("42.85"), D("0.00")),),
        subtotal=D("2000.00"),
        discount_total=D("200.00"),
        savings=D("200.00"),
        tax_total=D("85.71"),
        round_off=D("0.00"),
        grand_total=D("1800.00"),
        payments=(("CASH", D("1800.00")),),
        change=D("0"),
        footer="Thank you",
        return_policy="7 days",
        feedback_url="https://shop.test/f/token",
    )


@pytest.mark.req("POS-08")
def test_escpos_receipt_contains_totals_and_qr():
    data = render_escpos(_doc())
    assert data.startswith(b"@")
    assert b"INV/26-27/000001" in data and b"1,800.00" in data
    assert b"(k" in data  # QR code for the feedback link
    assert receipt.test_page_escpos("Shop").startswith(b"@")


@pytest.mark.req("RPT-07")
def test_exports_neutralise_formulas():
    csv = to_csv(["name", "amount"], [["=HYPERLINK(1)", "-5.00"]]).decode("utf-8-sig")
    assert "'=HYPERLINK" in csv and ",-5.00" in csv
    assert to_xlsx("Sales", ["a"], [["1"]])[:2] == b"PK"
