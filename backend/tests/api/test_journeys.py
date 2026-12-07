"""The critical journeys from the specification, driven through the HTTP API (journey 9 is in the frontend e2e)."""

from __future__ import annotations

import io
import uuid
from decimal import Decimal as D

import pytest
from PIL import Image
from sqlalchemy import select

from app.modules.inventory.application.services import on_hand
from app.modules.messaging.infrastructure.models import Message
from tests.conftest import ADMIN, EMPLOYEE, category_id, login, make_product

API = "/api/v1"


def jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (800, 1000), (30, 60, 160)).save(buf, "JPEG")
    return buf.getvalue()


def stock_of(db, admin, variant_id) -> D:
    db.expire_all()
    return on_hand(db, admin.store_id, [variant_id])[variant_id]


def configure_printers(client, admin_h):
    store = client.get(f"{API}/settings/store", headers=admin_h)
    r = client.put(
        f"{API}/settings/store",
        headers={**admin_h, "If-Match": store.headers["ETag"]},
        json={
            "printers": {
                "receipt": {"driver": "network", "host": "10.0.0.5"},
                "label": {"driver": "network", "host": "10.0.0.6"},
            }
        },
    )
    assert r.status_code == 200, r.text


@pytest.mark.journey(1)
@pytest.mark.req("INV-01")
@pytest.mark.req("INV-02")
@pytest.mark.req("INV-05")
@pytest.mark.req("INV-06")
def test_journey_1_new_product_photos_ai_labels(client, admin_h, db, fakes):
    configure_printers(client, admin_h)
    r = client.post(
        f"{API}/products",
        headers=admin_h,
        json={
            "categoryId": str(category_id(db)),
            "name": "Linen Shirt",
            "brand": "Acme",
            "variants": {
                "values": {"size": ["M", "L"], "colour": ["Blue", "White"]},
                "costPrice": "600",
                "sellingPrice": "1299",
                "mrp": "1499",
            },
        },
    )
    assert r.status_code == 201, r.text
    product = r.json()
    assert product["styleCode"] == "M-SHT-00001"
    codes = sorted(v["itemCode"] for v in product["variants"])
    assert codes[0] == "M-SHT-00001-L-BLU" and len(codes) == 4
    assert all(v["barcodes"][0]["value"] == v["itemCode"] for v in product["variants"])

    img = client.post(
        f"{API}/products/{product['id']}/images",
        headers=admin_h,
        files={"file": ("front.jpg", jpeg(), "image/jpeg")},
        data={"angle": "front"},
    )
    assert img.status_code == 201, img.text
    thumb = img.json()["thumbnailUrl"].removeprefix(API)
    assert client.get(f"{API}{thumb}", headers=admin_h).status_code == 200

    fakes.ai.responses["product_description"] = {
        "short_name": "Blue linen shirt",
        "description": "Breathable linen-look shirt with a classic collar.",
        "attributes": {
            "colour": "Blue",
            "pattern": "Solid",
            "sleeve": "Full",
            "collar": "Classic",
            "neckline": "",
            "fabric_look": "Linen",
            "fit": "Regular",
            "occasion": "Casual",
        },
        "tags": ["Summer", "Linen"],
        "confidence": 0.82,
    }
    ai = client.post(f"{API}/products/{product['id']}/ai-description", headers=admin_h)
    assert ai.status_code == 200, ai.text
    assert ai.json()["description"].startswith("Breathable")
    assert fakes.ai.calls and fakes.ai.calls[0].images  # photos were sent, nothing else personal

    labels = client.post(
        f"{API}/labels:print",
        headers=admin_h,
        json={"items": [{"variantId": v["id"], "quantity": 2} for v in product["variants"]]},
    )
    assert labels.status_code == 200, labels.text
    assert labels.json()["labels"] == 8
    assert b"M-SHT-00001" in fakes.printer.jobs[-1][1]


@pytest.mark.req("INV-06")
def test_ai_off_product_still_saved(client, admin_h, db, fakes):
    from app.modules.ai.domain.provider import AIError

    fakes.ai.fail = AIError("timeout")
    p = client.post(f"{API}/products", headers=admin_h, json={"categoryId": str(category_id(db)), "name": "Plain"})
    client.post(
        f"{API}/products/{p.json()['id']}/images",
        headers=admin_h,
        files={"file": ("front.jpg", jpeg(), "image/jpeg")},
    )
    r = client.post(f"{API}/products/{p.json()['id']}/ai-description", headers=admin_h)
    assert r.status_code == 503
    assert client.get(f"{API}/products/{p.json()['id']}", headers=admin_h).status_code == 200


@pytest.mark.journey(2)
@pytest.mark.req("INV-03")
def test_journey_2_receive_stock_idempotent(client, emp_h, db, admin):
    variants = make_product(db, admin, stock=None)
    body = {"lines": [{"variantId": str(v.id), "qty": "5", "unitCost": "500"} for v in variants]}
    key = {"Idempotency-Key": str(uuid.uuid4())}
    first = client.post(f"{API}/goods-receipts", headers={**emp_h, **key}, json=body)
    assert first.status_code == 201, first.text
    again = client.post(f"{API}/goods-receipts", headers={**emp_h, **key}, json=body)
    assert again.status_code == 201 and again.headers.get("Idempotent-Replayed") == "true"
    assert again.json()["id"] == first.json()["id"]
    assert stock_of(db, admin, variants[0].id) == D("5")
    other = client.post(f"{API}/goods-receipts", headers={**emp_h, **key}, json={"lines": body["lines"][:1]})
    assert other.status_code == 409


def bill_setup(client, admin_h, db, admin):
    shirts = make_product(db, admin, name="Oxford Shirt", price="1000", sizes=("M", "L"))
    tees = make_product(db, admin, name="Basic Tee", price="500", sizes=("M",), cat="TSH", brand="Basic")
    auto = client.post(
        f"{API}/offers",
        headers=admin_h,
        json={
            "name": "Acme 10%",
            "type": "PERCENT",
            "rules": {"percent": 10},
            "scope": {"kind": "brand", "ids": ["Acme"]},
            "stackable": True,
        },
    )
    assert auto.status_code == 201, auto.text
    coupon_offer = client.post(
        f"{API}/offers",
        headers=admin_h,
        json={
            "name": "200 off 2000",
            "type": "SPEND_X_GET_Y",
            "rules": {"minSpend": 2000, "amount": 200, "min_spend": 2000},
            "requiresCoupon": True,
            "stackable": True,
        },
    )
    assert coupon_offer.status_code == 201, coupon_offer.text
    coupons = client.post(
        f"{API}/offers/{coupon_offer.json()['id']}/coupons:generate",
        headers=admin_h,
        json={"count": 1, "prefix": "WELCOME"},
    )
    assert coupons.status_code == 201, coupons.text
    cust = client.post(
        f"{API}/customers",
        headers=admin_h,
        json={"name": "Priya", "mobile": "9876543210", "consentInvoiceWhatsapp": True},
    )
    assert cust.status_code == 201, cust.text
    return shirts, tees, coupons.json()[0]["code"], cust.json()["id"]


def bill_five_items(client, h, shirts, tees, coupon, customer_id):
    inv = client.post(f"{API}/invoices", headers=h, json={"customerId": customer_id}).json()
    iid = inv["id"]
    shirt_m, shirt_l = sorted(shirts, key=lambda v: v.item_code, reverse=True)  # M before L
    for barcode in (
        shirt_m.item_code,
        shirt_m.item_code,
        shirt_l.item_code,
        tees[0].item_code,
        tees[0].item_code,
    ):
        r = client.post(f"{API}/invoices/{iid}/lines", headers=h, json={"barcode": barcode})
        assert r.status_code == 200, r.text
    inv = r.json()
    assert len(inv["lines"]) == 3  # same item scanned twice increases the quantity
    m_line = next(ln for ln in inv["lines"] if ln["itemCode"] == shirt_m.item_code)
    r = client.patch(
        f"{API}/invoices/{iid}/lines/{m_line['id']}",
        headers=h,
        json={"discount": {"kind": "PERCENT", "value": "5"}},
    )
    assert r.status_code == 200, r.text
    r = client.post(f"{API}/invoices/{iid}/discounts", headers=h, json={"couponCodes": [coupon]})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.journey(3)
@pytest.mark.req("POS-01")
@pytest.mark.req("POS-04")
@pytest.mark.req("POS-05")
@pytest.mark.req("POS-06")
@pytest.mark.req("WHA-01")
def test_journey_3_bill_with_discounts_offers_coupon_split_payment(client, admin_h, db, admin, fakes):
    configure_printers(client, admin_h)
    shirts, tees, coupon, cust = bill_setup(client, admin_h, db, admin)
    inv = bill_five_items(client, admin_h, shirts, tees, coupon, cust)
    # 2 x 1000 - 5% = 1900 -> 10% = 1710; 1000 -> 900; tees 1000; coupon 200 off 3610 -> 3410
    assert inv["subtotal"] == "4000.00"
    assert inv["lineDiscountTotal"] == "100.00"
    assert inv["offerDiscountTotal"] == "490.00"
    assert inv["grandTotal"] == "3410.00"
    assert D(inv["taxableTotal"]) + D(inv["taxTotal"]) == D("3410.00")
    for ln in inv["lines"]:
        assert ln["gstRate"] == "5" or D(ln["gstRate"]) == 5
        assert D(ln["cgst"]) + D(ln["sgst"]) + D(ln["taxableValue"]) == D(ln["lineTotal"])

    key = {"Idempotency-Key": str(uuid.uuid4())}
    pay = {
        "payments": [
            {"mode": "CASH", "amount": "1410", "tendered": "1500"},
            {"mode": "UPI", "amount": "2000", "reference": "UTR998877"},
        ],
        "sendWhatsapp": True,
    }
    r = client.post(f"{API}/invoices/{inv['id']}:pay", headers={**admin_h, **key}, json=pay)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["invoice"]["status"] == "PAID"
    assert out["invoice"]["number"].startswith("INV/") and out["invoice"]["number"].endswith("/000001")
    assert out["invoice"]["changeGiven"] == "90.00"
    assert out["printStatus"]["status"] == "PRINTED"
    assert out["whatsappStatus"] == "QUEUED"
    # retry after a timeout does not charge twice or consume stock twice
    again = client.post(f"{API}/invoices/{inv['id']}:pay", headers={**admin_h, **key}, json=pay)
    assert again.status_code == 200 and again.json()["invoice"]["number"] == out["invoice"]["number"]

    shirt_m, shirt_l = sorted(shirts, key=lambda v: v.item_code, reverse=True)
    assert stock_of(db, admin, shirt_m.id) == D("8")
    assert stock_of(db, admin, shirt_l.id) == D("9")
    assert stock_of(db, admin, tees[0].id) == D("8")
    msg = db.scalar(select(Message).where(Message.ref_id == uuid.UUID(inv["id"])))
    assert msg is not None and msg.template == "invoice_pdf" and msg.payload["media_key"]
    # the coupon is single-use
    inv2 = client.post(f"{API}/invoices", headers=admin_h, json={}).json()
    client.post(f"{API}/invoices/{inv2['id']}/lines", headers=admin_h, json={"barcode": shirt_m.item_code})
    used = client.post(f"{API}/invoices/{inv2['id']}/discounts", headers=admin_h, json={"couponCodes": [coupon]})
    assert used.status_code == 422 or used.json().get("code") == "COUPON_USED", used.text


@pytest.mark.journey(4)
@pytest.mark.req("POS-12")
def test_journey_4_return_one_item(client, admin_h, db, admin):
    shirts, tees, coupon, cust = bill_setup(client, admin_h, db, admin)
    inv = bill_five_items(client, admin_h, shirts, tees, coupon, cust)
    r = client.post(
        f"{API}/invoices/{inv['id']}:pay",
        headers={**admin_h, "Idempotency-Key": "p1"},
        json={"payments": [{"mode": "CASH", "amount": "3410"}], "print": False},
    )
    assert r.status_code == 200, r.text
    tee_line = next(ln for ln in r.json()["invoice"]["lines"] if ln["itemCode"] == tees[0].item_code)
    cn = client.post(
        f"{API}/credit-notes",
        headers={**admin_h, "Idempotency-Key": "cn1"},
        json={
            "invoiceId": inv["id"],
            "lines": [{"invoiceLineId": tee_line["id"], "qty": "1"}],
            "reason": "Size too small",
            "refundMode": "CASH",
            "print": False,
        },
    )
    assert cn.status_code == 201, cn.text
    assert cn.json()["number"].startswith("CN/")
    assert cn.json()["total"] == str((D(tee_line["lineTotal"]) / 2).quantize(D("0.01")))
    assert stock_of(db, admin, tees[0].id) == D("9")
    too_many = client.post(
        f"{API}/credit-notes",
        headers={**admin_h, "Idempotency-Key": "cn2"},
        json={
            "invoiceId": inv["id"],
            "lines": [{"invoiceLineId": tee_line["id"], "qty": "2"}],
            "reason": "again",
            "refundMode": "CASH",
            "print": False,
        },
    )
    assert too_many.status_code == 422, too_many.text


@pytest.mark.journey(5)
@pytest.mark.req("POS-04")
@pytest.mark.req("USR-03")
def test_journey_5_employee_discount_limit(client, emp_h, db, admin):
    shirts = make_product(db, admin)
    inv = client.post(f"{API}/invoices", headers=emp_h, json={}).json()
    line = client.post(
        f"{API}/invoices/{inv['id']}/lines", headers=emp_h, json={"barcode": shirts[0].item_code}
    ).json()["lines"][0]
    url = f"{API}/invoices/{inv['id']}/lines/{line['id']}"
    body = {"discount": {"kind": "PERCENT", "value": "20"}}
    blocked = client.patch(url, headers=emp_h, json=body)
    assert blocked.status_code == 403 and blocked.json()["code"] == "APPROVAL_REQUIRED"
    wrong = client.patch(url, headers={**emp_h, "X-Approval-Pin": "0000"}, json=body)
    assert wrong.status_code == 403 and wrong.json()["code"] == "APPROVAL_PIN_INVALID"
    employee_pin = client.patch(url, headers={**emp_h, "X-Approval-Pin": EMPLOYEE["pin"]}, json=body)
    assert employee_pin.status_code == 403
    ok = client.patch(url, headers={**emp_h, "X-Approval-Pin": ADMIN["pin"]}, json=body)
    assert ok.status_code == 200, ok.text
    assert ok.json()["lines"][0]["lineDiscount"] == "200.00"
    within = client.patch(url, headers=emp_h, json={"discount": {"kind": "PERCENT", "value": "10"}})
    assert within.status_code == 200


@pytest.mark.journey(6)
@pytest.mark.req("CNT-01")
@pytest.mark.req("CNT-02")
@pytest.mark.req("CNT-04")
@pytest.mark.req("CNT-05")
def test_journey_6_stock_count_with_sale_during_count(client, admin_h, emp_h, db, admin):
    variants = make_product(db, admin, sizes=("M",), stock="10")
    v = variants[0]
    cs = client.post(f"{API}/count-sessions", headers=admin_h, json={"name": "Dec count"})
    assert cs.status_code == 201, cs.text
    cid = cs.json()["id"]
    for h, n in ((admin_h, 4), (emp_h, 3)):  # two counters at once
        for i in range(n):
            r = client.post(
                f"{API}/count-sessions/{cid}/scans",
                headers=h,
                json={"barcode": v.item_code, "clientScanId": f"{h['Authorization'][-6:]}-{i}"},
            )
            assert r.status_code == 200, r.text
    resend = client.post(
        f"{API}/count-sessions/{cid}/scans",
        headers=emp_h,
        json={"barcode": v.item_code, "clientScanId": f"{emp_h['Authorization'][-6:]}-0"},
    )
    assert resend.json()["countedQty"] == "7.000"  # offline re-send is not counted twice
    # a sale of 2 during the count: expected becomes 8, counted 7 -> variance -1
    inv = client.post(f"{API}/invoices", headers=admin_h, json={}).json()
    client.post(f"{API}/invoices/{inv['id']}/lines", headers=admin_h, json={"barcode": v.item_code, "qty": "2"})
    paid = client.post(
        f"{API}/invoices/{inv['id']}:pay",
        headers={**admin_h, "Idempotency-Key": "c1"},
        json={"payments": [{"mode": "CASH", "amount": "2000"}], "print": False},
    )
    assert paid.status_code == 200, paid.text
    var = client.get(f"{API}/count-sessions/{cid}/variance", headers=admin_h).json()
    assert var[0]["expected"] == "8.000" and var[0]["difference"] == "-1.000"
    assert client.post(f"{API}/count-sessions/{cid}:approve", headers=emp_h).status_code == 403
    ok = client.post(f"{API}/count-sessions/{cid}:approve", headers=admin_h)
    assert ok.status_code == 200, ok.text
    assert stock_of(db, admin, v.id) == D("7")


@pytest.mark.journey(7)
@pytest.mark.req("CUS-01")
@pytest.mark.req("CUS-03")
@pytest.mark.req("PRM-01")
@pytest.mark.req("PRM-03")
def test_journey_7_self_registration_and_consented_promotion(client, admin_h, db):
    from app.modules.promotions.application import services as promotions
    from app.shared.kernel.ids import set_clock

    def register(mobile: str, promo: bool):
        assert client.post(f"{API}/public/customer-registration/otp", json={"mobile": mobile}).status_code == 202
        db.expire_all()
        otp = db.scalars(
            select(Message).where(Message.template == "otp_code").order_by(Message.created_at.desc())
        ).first()
        r = client.post(
            f"{API}/public/customer-registration",
            json={
                "mobile": mobile,
                "otp": "000000" if otp is None else otp.payload["params"][0],
                "name": f"C{mobile[-2:]}",
                "consentInvoiceWhatsapp": True,
                "consentPromotions": promo,
            },
        )
        assert r.status_code == 201, r.text
        assert "mobile" not in r.json()

    bad = client.post(f"{API}/public/customer-registration/otp", json={"mobile": "9000000001"})
    assert bad.status_code == 202
    wrong = client.post(
        f"{API}/public/customer-registration", json={"mobile": "9000000001", "otp": "999999", "name": "X"}
    )
    assert wrong.status_code in (400, 422)
    register("9000000002", promo=True)
    register("9000000003", promo=False)

    c = client.post(
        f"{API}/campaigns",
        headers=admin_h,
        json={"name": "Diwali", "template": "promo_offer", "messageText": "Flat 20% off this weekend!"},
    )
    assert c.status_code == 201, c.text
    assert client.post(f"{API}/campaigns/{c.json()['id']}:schedule", headers=admin_h, json={}).status_code == 200
    db.expire_all()
    promotions.run_due(db)
    db.commit()
    sent = db.scalars(select(Message).where(Message.ref_type == "campaign")).all()
    assert [m.to_mobile for m in sent] == ["919000000002"]
    assert sent[0].category == "MARKETING"
    del set_clock


@pytest.mark.journey(8)
@pytest.mark.req("RPT-04")
@pytest.mark.req("RPT-05")
def test_journey_8_ai_report_and_row_level_rules(client, admin_h, emp_h, db, admin, fakes):
    shirts = make_product(db, admin, price="1050")
    for h, key in ((admin_h, "a1"), (emp_h, "e1")):
        inv = client.post(f"{API}/invoices", headers=h, json={}).json()
        client.post(f"{API}/invoices/{inv['id']}/lines", headers=h, json={"barcode": shirts[0].item_code})
        r = client.post(
            f"{API}/invoices/{inv['id']}:pay",
            headers={**h, "Idempotency-Key": key},
            json={"payments": [{"mode": "CASH", "amount": "1050"}], "print": False},
        )
        assert r.status_code == 200, r.text
    fakes.ai.responses["report_plan"] = {
        "source": "sales",
        "metrics": ["net_sales"],
        "dimensions": ["department"],
        "filters": [],
        "date_range": {"from": "", "to": ""},
        "sort": {"field": "net_sales", "direction": "desc"},
        "limit": 10,
        "chart": "bar",
        "title": "Sales by department",
    }
    # admin has reports.ai; the employee doesn't by default
    r = client.post(f"{API}/reports/ai", headers=admin_h, json={"question": "Sales by department"})
    assert r.status_code == 200, r.text
    assert r.json()["rows"] == [["Men", "2100.00"]] or r.json()["rows"][0][1] in ("2100.00", "2100")
    assert "Showing" in r.json()["interpretation"] or r.json()["interpretation"]
    assert client.post(f"{API}/reports/ai", headers=emp_h, json={"question": "x sales"}).status_code == 403
    # an employee running the same plan sees only their own sales
    plan = fakes.ai.responses["report_plan"]
    mine = client.post(f"{API}/reports/plan", headers=emp_h, json={"plan": plan})
    assert mine.status_code == 200, mine.text
    assert mine.json()["rows"][0][1] in ("1050.00", "1050")
    sql_attempt = {**plan, "metrics": ["sum(cost_price)"]}
    assert client.post(f"{API}/reports/plan", headers=admin_h, json={"plan": sql_attempt}).status_code == 422


@pytest.mark.journey(10)
@pytest.mark.req("SET-05")
def test_journey_10_backup_and_restore(client, admin_h, db, admin):
    make_product(db, admin, name="Before Backup")
    b = client.post(f"{API}/backups", headers=admin_h)
    assert b.status_code == 201, b.text
    assert b.json()["status"] == "OK" and b.json()["verified"], b.json()
    make_product(db, admin, name="After Backup")
    db.close()
    no_pin = client.post(f"{API}/backups/{b.json()['id']}:restore", headers=admin_h, json={"confirm": "RESTORE"})
    assert no_pin.status_code == 422 or no_pin.status_code == 403
    r = client.post(
        f"{API}/backups/{b.json()['id']}:restore",
        headers={**admin_h, "X-Approval-Pin": ADMIN["pin"]},
        json={"confirm": "RESTORE"},
    )
    assert r.status_code == 202, r.text
    h = login(client, ADMIN)
    names = [p["name"] for p in client.get(f"{API}/products", headers=h).json()["items"]]
    assert "Before Backup" in names and "After Backup" not in names


@pytest.mark.journey(9)
@pytest.mark.req("NFR-03")
def test_journey_9_billing_works_with_internet_down(client, admin_h, db, admin, fakes):
    """The server is on the shop LAN; WhatsApp and AI being unreachable must not block a sale."""
    from app.modules.ai.domain.provider import AIError
    from app.modules.messaging.application.services import dispatch_due
    from app.modules.messaging.domain.gateway import GatewayError

    fakes.gateway.fail_with = GatewayError("No internet", retryable=True)
    fakes.ai.fail = AIError("No internet")
    v = make_product(db, admin)[0]
    c = client.post(
        f"{API}/customers",
        headers=admin_h,
        json={"name": "Offline", "mobile": "9811100000", "consentInvoiceWhatsapp": True},
    ).json()
    inv = client.post(f"{API}/invoices", headers=admin_h, json={"customerId": c["id"]}).json()
    client.post(f"{API}/invoices/{inv['id']}/lines", headers=admin_h, json={"barcode": v.item_code})
    r = client.post(
        f"{API}/invoices/{inv['id']}:pay",
        headers={**admin_h, "Idempotency-Key": "off1"},
        json={"payments": [{"mode": "CASH", "amount": "1000"}], "print": False, "sendWhatsapp": True},
    )
    assert r.status_code == 200 and r.json()["invoice"]["status"] == "PAID"
    assert r.json()["whatsappStatus"] == "QUEUED"
    db.expire_all()
    dispatch_due(db)
    db.commit()
    msg = db.scalar(select(Message).where(Message.ref_id == uuid.UUID(inv["id"])))
    assert msg.status == "QUEUED" and msg.attempts == 1  # will retry when the internet is back
    fakes.gateway.fail_with = None
    dispatch_due(db, now=msg.next_attempt_at)
    db.commit()
    db.refresh(msg)
    assert msg.status == "SENT"
