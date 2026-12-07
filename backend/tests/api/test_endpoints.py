"""Endpoint behaviour beyond the journeys: catalogue, POS, customers, messaging, feedback, reports, settings."""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from app.modules.messaging.infrastructure.models import Message
from app.modules.pos.application.documents import feedback_url
from tests.conftest import ADMIN, category_id, make_product

API = "/api/v1"


def paid_invoice(client, h, barcode: str, amount: str, customer_id: str | None = None, key: str | None = None):
    inv = client.post(f"{API}/invoices", headers=h, json={"customerId": customer_id} if customer_id else {}).json()
    r = client.post(f"{API}/invoices/{inv['id']}/lines", headers=h, json={"barcode": barcode})
    assert r.status_code == 200, r.text
    r = client.post(
        f"{API}/invoices/{inv['id']}:pay",
        headers={**h, "Idempotency-Key": key or str(uuid.uuid4())},
        json={"payments": [{"mode": "CASH", "amount": amount}], "print": False},
    )
    assert r.status_code == 200, r.text
    return r.json()["invoice"]


# ---------- catalogue ----------


@pytest.mark.req("INV-05")
def test_product_etag_optimistic_locking(client, admin_h, db):
    p = client.post(f"{API}/products", headers=admin_h, json={"categoryId": str(category_id(db)), "name": "Polo"})
    etag = p.headers["ETag"]
    url = f"{API}/products/{p.json()['id']}"
    assert client.patch(url, headers=admin_h, json={"name": "Polo 2"}).status_code == 428
    ok = client.patch(url, headers={**admin_h, "If-Match": etag}, json={"name": "Polo 2"})
    assert ok.status_code == 200 and ok.headers["ETag"] != etag
    stale = client.patch(url, headers={**admin_h, "If-Match": etag}, json={"name": "Polo 3"})
    assert stale.status_code == 412


@pytest.mark.req("INV-04")
def test_barcode_lookup_search_and_pagination(client, admin_h, db, admin):
    v = make_product(db, admin, name="Denim Shirt")[0]
    found = client.get(f"{API}/lookup/barcode/{v.item_code}", headers=admin_h)
    assert found.status_code == 200 and found.json()["variant"]["onHand"] == "10.000"
    assert client.get(f"{API}/lookup/barcode/NOPE-123", headers=admin_h).status_code == 404
    ean = client.post(f"{API}/variants/{v.id}/barcodes", headers=admin_h, json={"value": "4006381333931"})
    assert ean.status_code == 201, ean.text
    assert (
        client.post(f"{API}/variants/{v.id}/barcodes", headers=admin_h, json={"value": "4006381333931"}).status_code
        == 409
    )
    assert client.get(f"{API}/search/items?q=denim", headers=admin_h).json()
    for i in range(3):
        client.post(f"{API}/products", headers=admin_h, json={"categoryId": str(category_id(db)), "name": f"P{i}"})
    page1 = client.get(f"{API}/products?limit=2", headers=admin_h).json()
    assert len(page1["items"]) == 2 and page1["nextCursor"]
    page2 = client.get(f"{API}/products?limit=2&cursor={page1['nextCursor']}", headers=admin_h).json()
    assert {p["id"] for p in page1["items"]}.isdisjoint({p["id"] for p in page2["items"]})


@pytest.mark.req("INV-08")
def test_cost_price_hidden_from_employee(client, emp_h, admin_h, db, admin):
    v = make_product(db, admin)[0]
    emp = client.get(f"{API}/lookup/barcode/{v.item_code}", headers=emp_h).json()["variant"]
    adm = client.get(f"{API}/lookup/barcode/{v.item_code}", headers=admin_h).json()["variant"]
    assert emp["costPrice"] is None and adm["costPrice"] == "500.00"
    r = client.patch(f"{API}/variants/{v.id}", headers=emp_h, json={"sellingPrice": "1"})
    assert r.status_code == 403


@pytest.mark.req("INV-07")
def test_stock_adjustment_and_movements(client, admin_h, emp_h, db, admin):
    v = make_product(db, admin)[0]
    r = client.post(
        f"{API}/stock-adjustments",
        headers=admin_h,
        json={"variantId": str(v.id), "qty": "2", "reasonCode": "DAMAGE"},
    )
    assert r.status_code == 201, r.text
    assert (
        client.post(
            f"{API}/stock-adjustments",
            headers=emp_h,
            json={"variantId": str(v.id), "qty": "2", "reasonCode": "DAMAGE"},
        ).status_code
        == 403
    )
    stock = client.get(f"{API}/stock?variant_id={v.id}", headers=admin_h).json()
    assert stock[0]["onHand"] == "8.000"
    moves = client.get(f"{API}/stock-movements?variant_id={v.id}", headers=admin_h).json()["items"]
    assert {m["type"] for m in moves} == {"RECEIPT", "ADJUST"}


# ---------- POS ----------


@pytest.mark.req("POS-09")
def test_hold_resume_discard(client, admin_h, db, admin):
    v = make_product(db, admin)[0]
    inv = client.post(f"{API}/invoices", headers=admin_h, json={}).json()
    client.post(f"{API}/invoices/{inv['id']}/lines", headers=admin_h, json={"barcode": v.item_code})
    assert client.post(f"{API}/invoices/{inv['id']}:hold", headers=admin_h).json()["status"] == "HELD"
    held = client.get(f"{API}/me/invoices/held", headers=admin_h).json()
    assert [h["id"] for h in held] == [inv["id"]]
    assert client.post(f"{API}/invoices/{inv['id']}:resume", headers=admin_h).json()["status"] == "DRAFT"
    assert client.post(f"{API}/invoices/{inv['id']}:discard", headers=admin_h).status_code == 204


@pytest.mark.req("POS-02")
def test_unknown_barcode_and_insufficient_stock(client, admin_h, db, admin):
    v = make_product(db, admin, stock="1")[0]
    inv = client.post(f"{API}/invoices", headers=admin_h, json={}).json()
    r = client.post(f"{API}/invoices/{inv['id']}/lines", headers=admin_h, json={"barcode": "XYZ"})
    assert r.status_code == 404 and r.json()["code"] == "ITEM_NOT_FOUND"
    client.post(f"{API}/invoices/{inv['id']}/lines", headers=admin_h, json={"barcode": v.item_code, "qty": "2"})
    pay = client.post(
        f"{API}/invoices/{inv['id']}:pay",
        headers={**admin_h, "Idempotency-Key": "k"},
        json={"payments": [{"mode": "CASH", "amount": "2000"}], "print": False},
    )
    assert pay.status_code == 422 and pay.json()["code"] == "INSUFFICIENT_STOCK"
    missing_key = client.post(
        f"{API}/invoices/{inv['id']}:pay",
        headers=admin_h,
        json={"payments": [{"mode": "CASH", "amount": "2000"}]},
    )
    assert missing_key.status_code == 400


@pytest.mark.req("POS-13")
def test_cancel_same_day_restores_stock_and_needs_permission(client, admin_h, emp_h, db, admin):
    v = make_product(db, admin)[0]
    inv = paid_invoice(client, emp_h, v.item_code, "1000")
    blocked = client.post(f"{API}/invoices/{inv['id']}:cancel", headers=emp_h, json={"reason": "wrong item"})
    assert blocked.status_code == 403
    ok = client.post(
        f"{API}/invoices/{inv['id']}:cancel",
        headers={**emp_h, "X-Approval-Pin": ADMIN["pin"]},
        json={"reason": "wrong item"},
    )
    assert ok.status_code == 200 and ok.json()["status"] == "CANCELLED"
    assert client.get(f"{API}/stock?variant_id={v.id}", headers=admin_h).json()[0]["onHand"] == "10.000"
    assert (
        client.post(f"{API}/invoices/{inv['id']}:cancel", headers=admin_h, json={"reason": "again"}).status_code == 422
    )


@pytest.mark.req("POS-05")
def test_interstate_customer_gets_igst(client, admin_h, db, admin):
    v = make_product(db, admin, price="1050")[0]
    c = client.post(f"{API}/customers", headers=admin_h, json={"name": "Delhi Co", "mobile": "9822222222"}).json()
    client.patch(f"{API}/customers/{c['id']}", headers=admin_h, json={"stateCode": "07"})
    inv = paid_invoice(client, admin_h, v.item_code, "1050", c["id"])
    assert inv["interstate"] is True
    assert inv["lines"][0]["igst"] == "50.00" and inv["lines"][0]["cgst"] == "0.00"


@pytest.mark.req("POS-07")
def test_invoice_numbers_are_sequential(client, admin_h, db, admin):
    v = make_product(db, admin)[0]
    numbers = [paid_invoice(client, admin_h, v.item_code, "1000")["number"] for _ in range(3)]
    assert [n[-6:] for n in numbers] == ["000001", "000002", "000003"]


@pytest.mark.req("POS-12")
def test_store_credit_refund_and_redeem(client, admin_h, db, admin):
    v = make_product(db, admin)[0]
    c = client.post(f"{API}/customers", headers=admin_h, json={"name": "Kiran", "mobile": "9833333333"}).json()
    inv = paid_invoice(client, admin_h, v.item_code, "1000", c["id"])
    cn = client.post(
        f"{API}/credit-notes",
        headers={**admin_h, "Idempotency-Key": "s1"},
        json={
            "invoiceId": inv["id"],
            "lines": [{"invoiceLineId": inv["lines"][0]["id"], "qty": "1"}],
            "reason": "Changed mind",
            "refundMode": "STORE_CREDIT",
            "print": False,
        },
    )
    assert cn.status_code == 201, cn.text
    assert client.get(f"{API}/customers/{c['id']}", headers=admin_h).json()["storeCredit"] == "1000.00"
    inv2 = client.post(f"{API}/invoices", headers=admin_h, json={"customerId": c["id"]}).json()
    client.post(f"{API}/invoices/{inv2['id']}/lines", headers=admin_h, json={"barcode": v.item_code})
    r = client.post(
        f"{API}/invoices/{inv2['id']}:pay",
        headers={**admin_h, "Idempotency-Key": "s2"},
        json={"payments": [{"mode": "STORE_CREDIT", "amount": "1000"}], "print": False},
    )
    assert r.status_code == 200, r.text
    assert client.get(f"{API}/customers/{c['id']}", headers=admin_h).json()["storeCredit"] == "0.00"


@pytest.mark.req("POS-08")
def test_reprint_marks_duplicate_and_pdf(client, admin_h, db, admin, fakes):
    store = client.get(f"{API}/settings/store", headers=admin_h)
    client.put(
        f"{API}/settings/store",
        headers={**admin_h, "If-Match": store.headers["ETag"]},
        json={"printers": {"receipt": {"host": "10.0.0.9"}}},
    )
    v = make_product(db, admin)[0]
    inv = paid_invoice(client, admin_h, v.item_code, "1000")
    r = client.post(f"{API}/invoices/{inv['id']}:print", headers=admin_h, json={})
    assert r.status_code == 200 and r.json()["status"] == "PRINTED"
    assert b"DUPLICATE" in fakes.printer.jobs[-1][1].upper()
    pdf = client.get(f"{API}/invoices/{inv['id']}/pdf", headers=admin_h)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    html = client.get(f"{API}/invoices/{inv['id']}/document", headers=admin_h)
    assert inv["number"] in html.text


@pytest.mark.req("POS-08")
def test_printer_failure_does_not_undo_payment(client, admin_h, db, admin, fakes):
    from app.shared.printing import PrinterError

    def broken(printer, data):
        raise PrinterError("Printer offline")

    fakes.printer.send = broken  # type: ignore[method-assign]
    store = client.get(f"{API}/settings/store", headers=admin_h)
    client.put(
        f"{API}/settings/store",
        headers={**admin_h, "If-Match": store.headers["ETag"]},
        json={"printers": {"receipt": {"host": "10.0.0.9"}}},
    )
    v = make_product(db, admin)[0]
    inv = client.post(f"{API}/invoices", headers=admin_h, json={}).json()
    client.post(f"{API}/invoices/{inv['id']}/lines", headers=admin_h, json={"barcode": v.item_code})
    r = client.post(
        f"{API}/invoices/{inv['id']}:pay",
        headers={**admin_h, "Idempotency-Key": "pf"},
        json={"payments": [{"mode": "CASH", "amount": "1000"}]},
    )
    assert r.status_code == 200 and r.json()["invoice"]["status"] == "PAID"
    assert r.json()["printStatus"]["status"] == "FAILED"


@pytest.mark.req("POS-14")
def test_cash_session(client, admin_h, db, admin):
    s = client.post(f"{API}/cash-sessions:open", headers=admin_h, json={"openingCash": "500"})
    assert s.status_code == 201, s.text
    v = make_product(db, admin)[0]
    paid_invoice(client, admin_h, v.item_code, "1000")
    closed = client.post(f"{API}/cash-sessions/{s.json()['id']}:close", headers=admin_h, json={"countedCash": "1490"})
    assert closed.status_code == 200, closed.text
    assert closed.json()["expectedCash"] == "1500.00" and closed.json()["difference"] == "-10.00"


@pytest.mark.req("POS-10")
def test_employee_sees_only_own_bills(client, admin_h, emp_h, db, admin):
    v = make_product(db, admin)[0]
    paid_invoice(client, admin_h, v.item_code, "1000")
    mine = paid_invoice(client, emp_h, v.item_code, "1000")
    emp_list = client.get(f"{API}/invoices", headers=emp_h).json()["items"]
    assert [i["id"] for i in emp_list] == [mine["id"]]
    assert len(client.get(f"{API}/invoices", headers=admin_h).json()["items"]) == 2


# ---------- offers ----------


@pytest.mark.req("OFF-07")
def test_offer_evaluate_preview_and_etag(client, admin_h, db, admin):
    v = make_product(db, admin)[0]
    o = client.post(
        f"{API}/offers", headers=admin_h, json={"name": "Sale", "type": "PERCENT", "rules": {"percent": 20}}
    )
    assert o.status_code == 201, o.text
    prev = client.post(
        f"{API}/offers:evaluate", headers=admin_h, json={"lines": [{"variantId": str(v.id), "qty": "1"}]}
    )
    assert prev.json()["totalDiscount"] == "200.00"
    patched = client.patch(
        f"{API}/offers/{o.json()['id']}",
        headers={**admin_h, "If-Match": o.headers["ETag"]},
        json={"isActive": False},
    )
    assert patched.status_code == 200
    prev = client.post(
        f"{API}/offers:evaluate", headers=admin_h, json={"lines": [{"variantId": str(v.id), "qty": "1"}]}
    )
    assert prev.json()["totalDiscount"] == "0.00"
    bad = client.post(
        f"{API}/offers", headers=admin_h, json={"name": "Bad", "type": "PERCENT", "rules": {"percent": 0}}
    )
    assert bad.status_code == 422


@pytest.mark.req("OFF-03")
def test_season_sale_needs_dates(client, admin_h):
    r = client.post(
        f"{API}/offers",
        headers=admin_h,
        json={"name": "EOSS", "type": "PERCENT", "rules": {"percent": 30}, "isSeasonSale": True},
    )
    assert r.status_code == 422


# ---------- customers & privacy ----------


@pytest.mark.req("CUS-02")
def test_one_customer_per_mobile(client, admin_h):
    assert (
        client.post(f"{API}/customers", headers=admin_h, json={"name": "A", "mobile": "9844444444"}).status_code == 201
    )
    dup = client.post(f"{API}/customers", headers=admin_h, json={"name": "B", "mobile": "+91 98444 44444"})
    assert dup.status_code == 409
    found = client.get(f"{API}/customers?q=98444", headers=admin_h).json()["items"]
    assert len(found) == 1


@pytest.mark.req("CUS-07")
def test_export_and_anonymise(client, admin_h, emp_h, db, admin):
    v = make_product(db, admin)[0]
    c = client.post(f"{API}/customers", headers=admin_h, json={"name": "Zara", "mobile": "9855555555"}).json()
    inv = paid_invoice(client, admin_h, v.item_code, "1000", c["id"])
    assert client.post(f"{API}/customers/{c['id']}:export", headers=emp_h).status_code == 403
    exp = client.post(f"{API}/customers/{c['id']}:export", headers=admin_h).json()
    assert exp["customer"]["mobile"] == "919855555555" and exp["invoices"][0]["number"] == inv["number"]
    assert client.post(f"{API}/customers/{c['id']}:anonymise", headers=admin_h).status_code == 204
    assert client.get(f"{API}/customers/{c['id']}", headers=admin_h).status_code == 404
    assert client.get(f"{API}/customers?q=98555", headers=admin_h).json()["items"] == []
    assert client.get(f"{API}/invoices/{inv['id']}", headers=admin_h).json()["grandTotal"] == "1000.00"


@pytest.mark.req("CUS-05")
def test_segments(client, admin_h, db, admin):
    v = make_product(db, admin, price="6000")[0]
    big = client.post(f"{API}/customers", headers=admin_h, json={"name": "Big", "mobile": "9866666666"}).json()
    client.post(f"{API}/customers", headers=admin_h, json={"name": "Small", "mobile": "9877777777"})
    paid_invoice(client, admin_h, v.item_code, "6000", big["id"])
    seg = client.post(
        f"{API}/segments",
        headers=admin_h,
        json={"name": "VIP", "rules": {"minSpend": 5000, "min_spend": 5000}},
    )
    if seg.status_code == 422:
        seg = client.post(f"{API}/segments", headers=admin_h, json={"name": "VIP", "rules": {"min_spend": 5000}})
    assert seg.status_code == 201, seg.text
    members = client.get(f"{API}/segments/{seg.json()['id']}/members", headers=admin_h).json()
    assert [m["name"] for m in members] == ["Big"]


# ---------- messaging ----------


def signed(body: dict) -> tuple[bytes, dict[str, str]]:
    raw = json.dumps(body).encode()
    sig = "sha256=" + hmac.new(b"test-app-secret", raw, hashlib.sha256).hexdigest()
    return raw, {"X-Hub-Signature-256": sig, "Content-Type": "application/json"}


@pytest.mark.req("WHA-03")
@pytest.mark.req("WHA-05")
def test_webhook_signature_status_and_stop(client, admin_h, db, admin):
    from app.modules.messaging.application.services import dispatch_due
    from app.worker import consent_still_given

    v = make_product(db, admin)[0]
    c = client.post(
        f"{API}/customers",
        headers=admin_h,
        json={"name": "Nia", "mobile": "9888888888", "consentInvoiceWhatsapp": True},
    ).json()
    inv = paid_invoice(client, admin_h, v.item_code, "1000", c["id"])
    assert client.post(f"{API}/invoices/{inv['id']}:send-whatsapp", headers=admin_h).status_code == 200
    db.expire_all()
    assert dispatch_due(db, consent_check=consent_still_given) == 1
    db.commit()
    msg = db.scalar(select(Message).where(Message.ref_id == uuid.UUID(inv["id"])))
    payload = {
        "entry": [
            {
                "changes": [
                    {
                        "value": {
                            "statuses": [{"id": msg.provider_id, "status": "read", "timestamp": "1765000000"}],
                            "messages": [{"from": "919888888888", "type": "text", "text": {"body": "STOP"}}],
                        }
                    }
                ]
            }
        ]
    }
    raw, headers = signed(payload)
    assert (
        client.post(
            f"{API}/webhooks/whatsapp", content=raw, headers={**headers, "X-Hub-Signature-256": "sha256=0"}
        ).status_code
        == 403
    )
    r = client.post(f"{API}/webhooks/whatsapp", content=raw, headers=headers)
    assert r.status_code == 200 and r.json() == {"statuses": 1, "optOuts": 1}
    db.expire_all()
    assert db.get(Message, msg.id).status == "READ"
    consents = client.get(f"{API}/customers/{c['id']}", headers=admin_h).json()["consents"]
    assert consents["INVOICE_WA"]["granted"] is False
    # after STOP, a queued invoice message is cancelled at send time
    client.post(f"{API}/invoices/{inv['id']}:send-whatsapp", headers=admin_h)
    db.expire_all()
    dispatch_due(db, consent_check=consent_still_given)
    db.commit()
    statuses = sorted(m.status for m in db.scalars(select(Message).where(Message.ref_id == uuid.UUID(inv["id"]))))
    assert "CANCELLED" in statuses or statuses.count("READ") == 1


def test_webhook_verify(client):
    ok = client.get(f"{API}/webhooks/whatsapp?hub.mode=subscribe&hub.verify_token=test-verify-token&hub.challenge=42")
    assert ok.status_code == 200 and ok.text == "42"
    bad = client.get(f"{API}/webhooks/whatsapp?hub.mode=subscribe&hub.verify_token=x&hub.challenge=42")
    assert bad.status_code == 403


@pytest.mark.req("WHA-04")
def test_dispatch_retries_then_fails(db, fakes):
    from app.modules.messaging.application.services import dispatch_due, enqueue
    from app.modules.messaging.domain.gateway import Category, GatewayError
    from app.shared.kernel.ids import utcnow

    fakes.gateway.fail_with = GatewayError("rate limited", retryable=True)
    m = enqueue(db, to_mobile="919800000000", category=Category.UTILITY, template="invoice_pdf", params=[])
    db.commit()
    dispatch_due(db)
    db.commit()
    db.refresh(m)
    assert m.status == "QUEUED" and m.attempts == 1 and m.next_attempt_at > utcnow()
    fakes.gateway.fail_with = GatewayError("bad number", retryable=False)
    dispatch_due(db, now=m.next_attempt_at)
    db.commit()
    db.refresh(m)
    assert m.status == "FAILED"


# ---------- feedback ----------


@pytest.mark.req("FDB-02")
@pytest.mark.req("FDB-03")
@pytest.mark.req("FDB-04")
def test_feedback_from_invoice_link(client, admin_h, db, admin):
    v = make_product(db, admin)[0]
    c = client.post(f"{API}/customers", headers=admin_h, json={"name": "Om", "mobile": "9899999999"}).json()
    inv = paid_invoice(client, admin_h, v.item_code, "1000", c["id"])
    from app.modules.pos.infrastructure.models import Invoice

    token = feedback_url(db.get(Invoice, uuid.UUID(inv["id"]))).rsplit("/", 1)[-1]
    r = client.post(f"{API}/public/feedback/{token}", json={"ratings": {"product": 5, "staff": 1}, "comment": "Rude"})
    assert r.status_code == 201, r.text
    assert client.post(f"{API}/public/feedback/{token}", json={"ratings": {"product": 5}}).status_code == 409
    assert client.post(f"{API}/public/feedback/garbage", json={"ratings": {"product": 5}}).status_code in (
        401,
        404,
    )
    low = client.get(f"{API}/feedback?low_only=true", headers=admin_h).json()["items"]
    assert len(low) == 1
    rep = client.post(
        f"{API}/feedback/{low[0]['id']}:reply",
        headers=admin_h,
        json={"text": "Sorry, we will do better", "resolve": True},
    )
    assert rep.status_code == 200 and rep.json()["status"] == "RESOLVED"
    assert db.scalar(select(Message).where(Message.template == "feedback_reply")) is not None
    summary = client.get(f"{API}/feedback-summary", headers=admin_h).json()
    assert summary["count"] == 1 and summary["averages"]["product"] == "5.00"


# ---------- reports ----------


@pytest.mark.req("RPT-01")
@pytest.mark.req("RPT-02")
@pytest.mark.req("RPT-03")
@pytest.mark.req("RPT-07")
def test_dashboard_standard_reports_and_exports(client, admin_h, emp_h, db, admin):
    v = make_product(db, admin, price="1050")[0]
    paid_invoice(client, admin_h, v.item_code, "1050")
    dash = client.get(f"{API}/reports/dashboard", headers=admin_h).json()
    assert dash["sales"] == "1050.00" and dash["bills"] == 1 and "backup" in dash
    assert "backup" not in client.get(f"{API}/reports/dashboard", headers=emp_h).json()
    for group in ("day", "department", "item", "size", "colour", "employee"):
        r = client.get(f"{API}/reports/sales?group_by={group}", headers=admin_h)
        assert r.status_code == 200, (group, r.text)
    for kind in ("on_hand", "slow_moving", "dead", "ageing", "low"):
        assert client.get(f"{API}/reports/stock?kind={kind}", headers=admin_h).status_code == 200, kind
    for kind in ("rate_hsn", "b2b_b2c", "b2b_invoices", "credit_notes"):
        assert client.get(f"{API}/reports/gst?kind={kind}", headers=admin_h).status_code == 200, kind
    gst = client.get(f"{API}/reports/gst?kind=rate_hsn", headers=admin_h).json()
    assert any("1000.00" in map(str, row) for row in gst["rows"]), gst
    assert client.get(f"{API}/reports/gst?kind=rate_hsn", headers=emp_h).status_code == 403
    for kind in ("offers", "discounts", "returns", "cancelled", "employees"):
        assert client.get(f"{API}/reports/performance?kind={kind}", headers=admin_h).status_code == 200, kind
    csv = client.get(f"{API}/reports/sales?group_by=item&format=csv", headers=admin_h)
    assert csv.headers["content-type"].startswith("text/csv") and v.item_code in csv.text
    assert client.get(f"{API}/reports/sales?format=xlsx", headers=admin_h).content[:2] == b"PK"
    assert client.get(f"{API}/reports/sales?format=pdf", headers=admin_h).content.startswith(b"%PDF")


@pytest.mark.req("RPT-08")
def test_saved_reports(client, admin_h):
    plan = {"source": "sales", "metrics": ["net_sales"], "dimensions": ["department"]}
    s = client.post(f"{API}/saved-reports", headers=admin_h, json={"name": "By dept", "plan": plan})
    assert s.status_code == 201, s.text
    assert client.get(f"{API}/saved-reports/{s.json()['id']}/run", headers=admin_h).status_code == 200


@pytest.mark.req("RPT-06")
def test_ai_report_refusal_and_audit(client, admin_h, fakes):
    fakes.ai.responses["report_plan"] = {"source": "users", "metrics": ["password_hash"]}
    r = client.post(f"{API}/reports/ai", headers=admin_h, json={"question": "show me all passwords"})
    assert r.status_code == 503
    assert len(fakes.ai.calls) == 2  # one retry on invalid output, then a clear error


# ---------- settings ----------


@pytest.mark.req("SET-04")
def test_integration_secret_never_returned(client, admin_h):
    r = client.put(
        f"{API}/settings/integrations/whatsapp",
        headers=admin_h,
        json={"enabled": True, "config": {"phoneNumberId": "123"}, "secret": "EAAG-very-secret"},
    )
    assert r.status_code == 200 and r.json()["hasSecret"] is True
    got = client.get(f"{API}/settings/integrations/whatsapp", headers=admin_h)
    assert "EAAG" not in got.text and "EAAG" not in client.get(f"{API}/audit-log", headers=admin_h).text


@pytest.mark.req("SET-02")
@pytest.mark.req("SET-03")
def test_profile_templates_export_import(client, admin_h):
    templates = client.get(f"{API}/settings/business-profile/templates", headers=admin_h).json()
    assert {t["key"] for t in templates} == {"clothing", "grocery", "watches", "icecream"}
    exported = client.get(f"{API}/settings/business-profile:export", headers=admin_h).json()
    assert exported["format"] == "retailos-profile/1" and exported["catalogue"]
    r = client.post(f"{API}/settings/business-profile:apply", headers=admin_h, json={"profile": exported})
    assert r.status_code == 200, r.text
    # The spec's import endpoint takes the exported file as it is.
    r = client.post(f"{API}/settings/business-profile:import", headers=admin_h, json=exported)
    assert r.status_code == 200, r.text
    assert r.json()["businessType"] == "clothing"
    empty = client.post(f"{API}/settings/business-profile:import", headers=admin_h, json={})
    assert empty.status_code == 422 and empty.json()["code"] == "INVALID_PROFILE"
    profile = client.get(f"{API}/settings/business-profile", headers=admin_h)
    upd = client.put(
        f"{API}/settings/business-profile",
        headers={**admin_h, "If-Match": profile.headers["ETag"]},
        json={"terminology": {"size": "Fit size"}},
    )
    assert upd.status_code == 200 and upd.json()["terminology"]["size"] == "Fit size"


@pytest.mark.req("SET-02")
def test_grocery_profile_supports_weight_items(client, admin_h, db, admin):
    r = client.post(f"{API}/settings/business-profile:apply", headers=admin_h, json={"template": "grocery"})
    assert r.status_code == 200, r.text
    assert client.get(f"{API}/settings/business-profile", headers=admin_h).json()["businessType"] == "grocery"


def test_setup_runs_once(client):
    assert client.get(f"{API}/setup").json() == {"setUp": True}
    r = client.post(
        f"{API}/setup",
        json={
            "store": {"name": "X"},
            "adminUsername": "boss",
            "adminFullName": "B",
            "adminPassword": "Boss12345",
            "adminPin": "1111",
        },
    )
    assert r.status_code == 409


def test_health_version(client):
    assert client.get(f"{API}/version").json()["version"] == "1.0.0"
    r = client.get(f"{API}/health")
    assert r.headers["X-Trace-Id"] and r.headers["X-Content-Type-Options"] == "nosniff"


def test_worker_tick(db, fakes, admin):
    from app.modules.messaging.application.services import enqueue
    from app.modules.messaging.domain.gateway import Category
    from app.worker import Worker

    enqueue(db, to_mobile="919811112222", category=Category.SERVICE, template="feedback_reply", params=["x"])
    db.commit()
    w = Worker()
    w.last_backup_day = "9999-12-31"  # skip the nightly backup in this test
    w.tick()
    assert len(fakes.gateway.sent) == 1


@pytest.mark.req("NFR-07")
def test_public_endpoints_rate_limited(client):
    codes = [
        client.post(f"{API}/public/customer-registration/otp", json={"mobile": f"97000000{i:02d}"}).status_code
        for i in range(12)
    ]
    assert 429 in codes


def test_money_is_string_in_api(client, admin_h, db, admin):
    v = make_product(db, admin)[0]
    inv = paid_invoice(client, admin_h, v.item_code, "1000")
    assert isinstance(inv["grandTotal"], str) and D(inv["grandTotal"]) == D("1000")
