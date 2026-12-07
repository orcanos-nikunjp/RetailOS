"""Item codes, attributes, barcodes, ledger, counting, messaging, customers, users, feedback rules."""

from __future__ import annotations

import hashlib
import hmac
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest

from app.modules.catalogue.domain.attributes import (
    AttributeSpec,
    parse_options,
    validate_values,
    variant_combinations,
)
from app.modules.catalogue.domain.barcodes import ean13_check_digit, guess_type, validate_barcode
from app.modules.catalogue.domain.item_code import CodeContext, CodeFormat, SegmentCodeGenerator
from app.modules.counting.domain.variance import VarianceLine
from app.modules.customers.domain.rules import (
    CustomerFacts,
    mask_mobile,
    matches,
    normalize_mobile,
    validate_segment_rules,
)
from app.modules.feedback.domain.rules import is_low, validate_ratings
from app.modules.inventory.domain.ledger import (
    AdjustReason,
    ensure_available,
    on_hand_from,
    signed_adjustment,
)
from app.modules.messaging.domain.gateway import (
    Category,
    Status,
    is_opt_out,
    next_allowed_send,
    parse_webhook,
    retry_delay,
    verify_signature,
)
from app.modules.users.domain.rules import validate_password, validate_pin, validate_username
from app.shared.kernel.errors import DomainError

FMT = {
    "separator": "-",
    "segments": [
        {"type": "department"},
        {"type": "category"},
        {"type": "sequence", "length": 5},
        {"type": "attribute", "name": "size"},
        {"type": "attribute", "name": "colour"},
    ],
}


class Seq:
    def __init__(self) -> None:
        self.n: dict[str, int] = {}

    def next_value(self, key: str) -> int:
        self.n[key] = self.n.get(key, 0) + 1
        return self.n[key]


@pytest.mark.req("INV-01")
class TestItemCode:
    def test_spec_example(self):
        gen = SegmentCodeGenerator(CodeFormat.from_dict(FMT))
        ctx = CodeContext("M", "SHT", attributes={"size": "L", "colour": "BLU"})
        style = gen.style_code(ctx, 123)
        assert style == "M-SHT-00123"
        assert gen.item_code(style, ctx) == "M-SHT-00123-L-BLU"

    def test_sequence_per_category(self):
        gen, seq = SegmentCodeGenerator(CodeFormat.from_dict(FMT)), Seq()
        a = gen.new_style_code(CodeContext("M", "SHT"), seq)
        b = gen.new_style_code(CodeContext("M", "SHT"), seq)
        c = gen.new_style_code(CodeContext("W", "TOP"), seq)
        assert (a, b, c) == ("M-SHT-00001", "M-SHT-00002", "W-TOP-00001")

    def test_format_needs_one_sequence(self):
        with pytest.raises(DomainError):
            CodeFormat.from_dict({"separator": "-", "segments": [{"type": "department"}]})


@pytest.mark.req("INV-02")
class TestAttributes:
    SPECS = [
        AttributeSpec("size", "Size", "size", True, True, parse_options(["S", "M", "L"])),
        AttributeSpec(
            "colour",
            "Colour",
            "colour",
            True,
            True,
            parse_options([{"code": "BLU", "label": "Blue"}, {"code": "RED", "label": "Red"}]),
        ),
        AttributeSpec("fit", "Fit", "list", False, False, parse_options(["Slim", "Regular"])),
    ]

    def test_combinations(self):
        combos = variant_combinations(self.SPECS, {"size": ["S", "M"], "colour": ["Blue", "Red"]})
        assert len(combos) == 4

    def test_option_code_from_label(self):
        assert self.SPECS[1].option_code("Blue") == "BLU"

    def test_invalid_option(self):
        with pytest.raises(DomainError):
            validate_values(self.SPECS, {"fit": "Baggy"}, variant=False)


@pytest.mark.req("INV-04")
class TestBarcodes:
    def test_ean13(self):
        assert ean13_check_digit("400638133393") == 1
        assert validate_barcode("4006381333931", "EAN13") == "4006381333931"
        with pytest.raises(DomainError):
            validate_barcode("4006381333932", "EAN13")

    def test_guess(self):
        assert guess_type("4006381333931") == "EAN13"
        assert guess_type("M-SHT-00001-L-BLU") == "CODE128"


@pytest.mark.req("INV-07")
class TestLedger:
    def test_signed_adjustments(self):
        assert signed_adjustment(AdjustReason.DAMAGE, D("2")) == D("-2")
        assert signed_adjustment(AdjustReason.FOUND, D("2")) == D("2")

    def test_negative_stock_blocked_unless_allowed(self):
        with pytest.raises(DomainError) as e:
            ensure_available(D("1"), D("-2"), False, "X")
        assert e.value.code == "INSUFFICIENT_STOCK"
        ensure_available(D("1"), D("-2"), True, "X")

    def test_on_hand_is_sum_of_movements(self):
        assert on_hand_from([D("10"), D("-3"), D("1")]) == D("8")


@pytest.mark.req("CNT-04")
def test_variance_accounts_for_sales_during_count():
    v = VarianceLine(expected_at_snapshot=D("10"), movements_since=D("-2"), counted=D("7"), unit_cost=D("100"))
    assert v.expected_now == D("8")
    assert v.difference == D("-1")
    assert v.value == D("-100.00")


class TestMessagingRules:
    @pytest.mark.req("PRM-03")
    def test_marketing_quiet_hours(self):
        night = datetime(2026, 12, 6, 17, 0, tzinfo=UTC)  # 22:30 IST
        resume = next_allowed_send(night, Category.MARKETING)
        assert resume == datetime(2026, 12, 7, 3, 30, tzinfo=UTC)  # 09:00 IST next day
        assert next_allowed_send(night, Category.UTILITY) == night
        day = datetime(2026, 12, 6, 6, 0, tzinfo=UTC)  # 11:30 IST
        assert next_allowed_send(day, Category.MARKETING) == day

    @pytest.mark.req("WHA-04")
    def test_retry_backoff(self):
        assert retry_delay(1) == timedelta(seconds=30)
        assert retry_delay(3) == timedelta(seconds=120)
        assert retry_delay(20) == timedelta(hours=1)

    @pytest.mark.req("WHA-03")
    def test_signature(self):
        body = b'{"a":1}'
        sig = "sha256=" + hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()
        assert verify_signature("s3cret", body, sig)
        assert not verify_signature("s3cret", body + b" ", sig)
        assert not verify_signature("", body, sig)

    @pytest.mark.req("WHA-05")
    def test_opt_out_words(self):
        assert is_opt_out(" stop ")
        assert not is_opt_out("stop sending maybe")

    def test_parse_webhook(self):
        payload = {
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "statuses": [{"id": "wamid.1", "status": "delivered", "timestamp": "1765000000"}],
                                "messages": [{"from": "919876543210", "type": "text", "text": {"body": "STOP"}}],
                            }
                        }
                    ]
                }
            ]
        }
        statuses, texts = parse_webhook(payload)
        assert statuses[0].status == Status.DELIVERED
        assert texts[0].text == "STOP"


class TestCustomerRules:
    @pytest.mark.req("CUS-02")
    def test_normalize_mobile(self):
        assert normalize_mobile("98765 43210") == "919876543210"
        assert normalize_mobile("+91-98765-43210") == "919876543210"
        assert normalize_mobile("09876543210") == "919876543210"
        with pytest.raises(DomainError):
            normalize_mobile("12345")

    def test_mask(self):
        assert mask_mobile("919876543210").endswith("10")
        assert "8765" not in mask_mobile("919876543210")

    @pytest.mark.req("CUS-06")
    def test_segments(self):
        validate_segment_rules({"birthday_this_month": True})
        with pytest.raises(DomainError):
            validate_segment_rules({"favourite_food": "x"})
        facts = CustomerFacts(
            birthday=date(1990, 12, 20),
            anniversary=None,
            gender="female",
            last_visit_at=None,
            spend_in_window=D("6000"),
        )
        assert matches({"birthday_this_month": True, "min_spend": 5000}, facts, date(2026, 12, 6))
        assert not matches({"min_spend": 10000}, facts, date(2026, 12, 6))


class TestUserRules:
    @pytest.mark.req("USR-01")
    def test_password_and_pin(self):
        validate_password("Secret123")
        for bad in ("short1", "lettersonly", "12345678"):
            with pytest.raises(DomainError):
                validate_password(bad)
        validate_pin("1234")
        with pytest.raises(DomainError):
            validate_pin("12")
        with pytest.raises(DomainError):
            validate_username("a b")


@pytest.mark.req("FDB-01")
def test_feedback_ratings():
    assert validate_ratings({"product": 5, "staff": 2}) == {"product": 5, "staff": 2}
    assert is_low({"product": 5, "staff": 2})
    with pytest.raises(DomainError):
        validate_ratings({"product": 6})
    with pytest.raises(DomainError):
        validate_ratings({"weather": 3})
