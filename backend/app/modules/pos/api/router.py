from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Response
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import Field
from sqlalchemy.orm import Session

from app.modules.pos.application import cash, documents
from app.modules.pos.application import services as svc
from app.modules.pos.domain.billing import PaymentInput
from app.modules.pos.infrastructure.models import CreditNote, Invoice
from app.modules.users.api.deps import approval_pin, current_actor, require
from app.shared.api.http import idempotent
from app.shared.api.schemas import ApiModel, MoneyStr, Page, QtyStr, clamp_limit, decode_cursor, encode_cursor
from app.shared.db.base import get_session
from app.shared.kernel.actor import Actor, Perm
from app.shared.kernel.errors import DomainError

router = APIRouter(tags=["pos"])


class DiscountIn(ApiModel):
    kind: Literal["PERCENT", "AMOUNT"]
    value: Decimal = Field(ge=0)


class LineOut(ApiModel):
    id: uuid.UUID
    variant_id: uuid.UUID
    item_code: str
    name: str
    variant_attributes: dict[str, Any]
    hsn: str
    qty: QtyStr
    unit_price: MoneyStr
    list_price: MoneyStr
    mrp: MoneyStr
    manual_discount: dict[str, Any] | None
    line_discount: MoneyStr
    offer_discount: MoneyStr
    offer_names: list[str]
    bill_discount: MoneyStr
    taxable_value: MoneyStr
    gst_rate: Decimal
    cgst: MoneyStr
    sgst: MoneyStr
    igst: MoneyStr
    line_total: MoneyStr
    is_gift: bool
    returned_qty: QtyStr


class PaymentOut(ApiModel):
    mode: str
    amount: MoneyStr
    reference: str | None
    tendered: MoneyStr | None


class InvoiceOut(ApiModel):
    id: uuid.UUID
    number: str | None
    status: str
    customer_id: uuid.UUID | None
    customer_name: str | None
    cashier_name: str
    interstate: bool
    bill_discount: dict[str, Any] | None
    coupon_codes: list[str]
    offers_applied: list[dict[str, Any]]
    subtotal: MoneyStr
    line_discount_total: MoneyStr
    offer_discount_total: MoneyStr
    bill_discount_total: MoneyStr
    discount_total: MoneyStr
    taxable_total: MoneyStr
    tax_total: MoneyStr
    round_off: MoneyStr
    grand_total: MoneyStr
    change_given: MoneyStr
    created_at: datetime
    paid_at: datetime | None
    held_at: datetime | None
    cancelled_at: datetime | None
    cancel_reason: str | None
    lines: list[LineOut]
    payments: list[PaymentOut]


class InvoiceSummary(ApiModel):
    id: uuid.UUID
    number: str | None
    status: str
    customer_name: str | None
    cashier_name: str
    grand_total: MoneyStr
    created_at: datetime
    paid_at: datetime | None


class DraftIn(ApiModel):
    customer_id: uuid.UUID | None = None


class LineIn(ApiModel):
    barcode: str | None = Field(default=None, max_length=60)
    variant_id: uuid.UUID | None = None
    qty: Decimal = Field(default=Decimal("1"), gt=0, le=10000)


class LinePatch(ApiModel):
    qty: Decimal | None = Field(default=None, gt=0, le=10000)
    unit_price: Decimal | None = Field(default=None, gt=0)
    discount: DiscountIn | None = None


class BillDiscountIn(ApiModel):
    kind: Literal["PERCENT", "AMOUNT"] | None = None
    value: Decimal | None = Field(default=None, ge=0)
    coupon_codes: list[str] | None = None


class CustomerIn(ApiModel):
    customer_id: uuid.UUID | None


class PaymentIn(ApiModel):
    mode: Literal["CASH", "UPI", "CARD", "STORE_CREDIT", "CREDIT_NOTE"]
    amount: Decimal = Field(gt=0)
    reference: str | None = Field(default=None, max_length=60)
    tendered: Decimal | None = Field(default=None, gt=0)


class PayIn(ApiModel):
    payments: list[PaymentIn] = Field(min_length=1, max_length=6)
    print: bool = True
    paper: Literal["80mm", "A4"] = "80mm"
    send_whatsapp: bool = False


class PayOut(ApiModel):
    invoice: InvoiceOut
    print_status: dict[str, str] | None
    whatsapp_status: str


class CancelIn(ApiModel):
    reason: str = Field(min_length=3, max_length=500)


class PrintIn(ApiModel):
    paper: Literal["80mm", "A4"] = "80mm"


def out(inv: Invoice) -> InvoiceOut:
    return InvoiceOut.model_validate(inv)


@router.post("/invoices", response_model=InvoiceOut, status_code=201)
def create_invoice(
    body: DraftIn | None = None,
    actor: Actor = Depends(require(Perm.POS_BILL)),
    session: Session = Depends(get_session, scope="function"),
) -> InvoiceOut:
    return out(svc.create_draft(session, actor, body.customer_id if body else None))


@router.get("/invoices", response_model=Page[InvoiceSummary])
def list_invoices(
    status: str | None = None,
    q: str | None = None,
    customer_id: uuid.UUID | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: int = 50,
    cursor: str | None = None,
    actor: Actor = Depends(require(Perm.POS_BILL)),
    session: Session = Depends(get_session, scope="function"),
) -> Page[InvoiceSummary]:
    limit = clamp_limit(limit)
    rows = svc.list_invoices(
        session, actor, status, q, customer_id, date_from, date_to, decode_cursor(cursor), limit + 1
    )
    return Page[InvoiceSummary](
        items=[InvoiceSummary.model_validate(r) for r in rows[:limit]],
        next_cursor=encode_cursor(rows[limit - 1].id) if len(rows) > limit else None,
    )


@router.post("/invoices/{invoice_id}/lines", response_model=InvoiceOut)
def add_line(
    invoice_id: uuid.UUID,
    body: LineIn,
    actor: Actor = Depends(require(Perm.POS_BILL)),
    session: Session = Depends(get_session, scope="function"),
) -> InvoiceOut:
    return out(
        svc.add_line(session, actor, invoice_id, variant_id=body.variant_id, barcode=body.barcode, quantity=body.qty)
    )


@router.patch("/invoices/{invoice_id}/lines/{line_id}", response_model=InvoiceOut)
def update_line(
    invoice_id: uuid.UUID,
    line_id: uuid.UUID,
    body: LinePatch,
    pin: str | None = Depends(approval_pin),
    actor: Actor = Depends(require(Perm.POS_BILL)),
    session: Session = Depends(get_session, scope="function"),
) -> InvoiceOut:
    data = body.model_dump(exclude_unset=True)
    return out(svc.update_line(session, actor, invoice_id, line_id, data, pin))


@router.delete("/invoices/{invoice_id}/lines/{line_id}", response_model=InvoiceOut)
def delete_line(
    invoice_id: uuid.UUID,
    line_id: uuid.UUID,
    actor: Actor = Depends(require(Perm.POS_BILL)),
    session: Session = Depends(get_session, scope="function"),
) -> InvoiceOut:
    return out(svc.remove_line(session, actor, invoice_id, line_id))


@router.post("/invoices/{invoice_id}/discounts", response_model=InvoiceOut)
def bill_discount(
    invoice_id: uuid.UUID,
    body: BillDiscountIn,
    pin: str | None = Depends(approval_pin),
    actor: Actor = Depends(require(Perm.POS_BILL)),
    session: Session = Depends(get_session, scope="function"),
) -> InvoiceOut:
    inv = None
    if body.coupon_codes is not None:
        inv = svc.set_coupons(session, actor, invoice_id, body.coupon_codes)
    if "kind" in body.model_fields_set or "value" in body.model_fields_set:
        inv = svc.set_bill_discount(session, actor, invoice_id, body.kind, body.value, pin)
    return out(inv or svc.resume(session, actor, invoice_id))


@router.put("/invoices/{invoice_id}/customer", response_model=InvoiceOut)
def set_customer(
    invoice_id: uuid.UUID,
    body: CustomerIn,
    actor: Actor = Depends(require(Perm.POS_BILL)),
    session: Session = Depends(get_session, scope="function"),
) -> InvoiceOut:
    return out(svc.set_customer(session, actor, invoice_id, body.customer_id))


@router.post("/invoices/{invoice_id}:hold", response_model=InvoiceOut)
def hold(
    invoice_id: uuid.UUID,
    actor: Actor = Depends(require(Perm.POS_BILL)),
    session: Session = Depends(get_session, scope="function"),
) -> InvoiceOut:
    return out(svc.hold(session, actor, invoice_id))


@router.post("/invoices/{invoice_id}:resume", response_model=InvoiceOut)
def resume(
    invoice_id: uuid.UUID,
    actor: Actor = Depends(require(Perm.POS_BILL)),
    session: Session = Depends(get_session, scope="function"),
) -> InvoiceOut:
    return out(svc.resume(session, actor, invoice_id))


@router.post("/invoices/{invoice_id}:discard", status_code=204)
def discard(
    invoice_id: uuid.UUID,
    actor: Actor = Depends(require(Perm.POS_BILL)),
    session: Session = Depends(get_session, scope="function"),
) -> Response:
    svc.discard(session, actor, invoice_id)
    return Response(status_code=204)


@router.post("/invoices/{invoice_id}:pay", response_model=PayOut)
def pay(
    invoice_id: uuid.UUID,
    body: PayIn,
    idempotency_key: str | None = Header(default=None),
    actor: Actor = Depends(require(Perm.POS_BILL)),
    session: Session = Depends(get_session, scope="function"),
) -> JSONResponse:
    """Idempotent: a retried payment returns the first result instead of charging twice."""

    def action() -> PayOut:
        inv = svc.pay(
            session,
            actor,
            invoice_id,
            [PaymentInput(p.mode, p.amount, p.reference, p.tendered) for p in body.payments],
        )
        print_status = (
            documents.print_doc(session, actor, documents.build_doc(session, inv), body.paper) if body.print else None
        )
        wa = "SKIPPED"
        if body.send_whatsapp:
            if svc.wants_whatsapp(session, inv):
                documents.send_whatsapp(session, actor, inv)
                wa = "QUEUED"
            else:
                wa = "NO_CONSENT"
        return PayOut(invoice=out(inv), print_status=print_status, whatsapp_status=wa)

    return idempotent(session, actor, idempotency_key, f"invoices/{invoice_id}:pay", body, action)


@router.post("/invoices/{invoice_id}:print")
def print_invoice(
    invoice_id: uuid.UUID,
    body: PrintIn | None = None,
    actor: Actor = Depends(require(Perm.POS_BILL)),
    session: Session = Depends(get_session, scope="function"),
) -> dict[str, str]:
    inv = svc.get_invoice(session, invoice_id, actor)
    if inv.status not in ("PAID", "CANCELLED"):
        raise DomainError("Only paid bills can be printed", code="INVOICE_NOT_PAID")
    return documents.print_doc(
        session, actor, documents.build_doc(session, inv, duplicate=True), body.paper if body else "80mm"
    )


@router.get("/invoices/{invoice_id}/document", response_class=HTMLResponse)
def invoice_html(
    invoice_id: uuid.UUID,
    actor: Actor = Depends(require(Perm.POS_BILL)),
    session: Session = Depends(get_session, scope="function"),
) -> HTMLResponse:
    """A4 HTML for browser printing (same template as the PDF)."""
    return HTMLResponse(documents.html_for(session, svc.get_invoice(session, invoice_id, actor)))


@router.get(
    "/invoices/{invoice_id}/pdf",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}}},
)
def invoice_pdf(
    invoice_id: uuid.UUID,
    actor: Actor = Depends(require(Perm.POS_BILL)),
    session: Session = Depends(get_session, scope="function"),
) -> Response:
    from app.modules.pos.infrastructure.documents import render_pdf

    inv = svc.get_invoice(session, invoice_id, actor)
    return Response(render_pdf(documents.build_doc(session, inv)), media_type="application/pdf")


@router.post("/invoices/{invoice_id}:send-whatsapp")
def send_whatsapp(
    invoice_id: uuid.UUID,
    actor: Actor = Depends(require(Perm.POS_BILL)),
    session: Session = Depends(get_session, scope="function"),
) -> dict[str, str]:
    return {
        "status": "QUEUED",
        "messageId": documents.send_whatsapp(session, actor, svc.get_invoice(session, invoice_id, actor)),
    }


@router.post("/invoices/{invoice_id}:cancel", response_model=InvoiceOut)
def cancel(
    invoice_id: uuid.UUID,
    body: CancelIn,
    pin: str | None = Depends(approval_pin),
    actor: Actor = Depends(require(Perm.POS_BILL)),
    session: Session = Depends(get_session, scope="function"),
) -> InvoiceOut:
    return out(svc.cancel(session, actor, invoice_id, body.reason, pin))


@router.get("/invoices/{invoice_id}", response_model=InvoiceOut)
def get_invoice(
    invoice_id: uuid.UUID,
    actor: Actor = Depends(require(Perm.POS_BILL)),
    session: Session = Depends(get_session, scope="function"),
) -> InvoiceOut:
    return out(svc.get_invoice(session, invoice_id, actor))


# ---------- returns ----------


class ReturnLineIn(ApiModel):
    invoice_line_id: uuid.UUID
    qty: Decimal = Field(gt=0)


class CreditNoteIn(ApiModel):
    invoice_id: uuid.UUID
    lines: list[ReturnLineIn] = Field(min_length=1)
    reason: str = Field(min_length=3, max_length=500)
    refund_mode: Literal["CASH", "UPI", "CARD", "STORE_CREDIT", "CREDIT_NOTE", "ORIGINAL"] = "ORIGINAL"
    print: bool = True


class CreditNoteLineOut(ApiModel):
    invoice_line_id: uuid.UUID
    variant_id: uuid.UUID
    qty: QtyStr
    amount: MoneyStr
    taxable_value: MoneyStr
    gst_rate: Decimal
    cgst: MoneyStr
    sgst: MoneyStr
    igst: MoneyStr


class CreditNoteOut(ApiModel):
    id: uuid.UUID
    number: str
    original_invoice_id: uuid.UUID
    reason: str
    refund_mode: str
    total: MoneyStr
    tax_total: MoneyStr
    redeemed_amount: MoneyStr
    approved_by: str | None
    created_at: datetime
    lines: list[CreditNoteLineOut]


@router.post("/credit-notes", response_model=CreditNoteOut, status_code=201)
def create_credit_note(
    body: CreditNoteIn,
    idempotency_key: str | None = Header(default=None),
    pin: str | None = Depends(approval_pin),
    actor: Actor = Depends(require(Perm.POS_BILL)),
    session: Session = Depends(get_session, scope="function"),
) -> JSONResponse:
    def action() -> CreditNoteOut:
        cn = svc.create_credit_note(
            session,
            actor,
            body.invoice_id,
            [ln.model_dump() for ln in body.lines],
            body.reason,
            body.refund_mode,
            pin,
        )
        if body.print:
            inv = svc.get_invoice(session, body.invoice_id, actor)
            documents.print_doc(session, actor, documents.build_credit_note_doc(session, cn, inv))
        return CreditNoteOut.model_validate(cn)

    return idempotent(session, actor, idempotency_key, "credit-notes", body, action, status_code=201)


@router.get("/credit-notes/{cn_id}", response_model=CreditNoteOut)
def get_credit_note(
    cn_id: uuid.UUID,
    actor: Actor = Depends(require(Perm.POS_BILL)),
    session: Session = Depends(get_session, scope="function"),
) -> CreditNote:
    return svc.get_credit_note(session, actor, cn_id)


# ---------- cash sessions ----------


class OpenCashIn(ApiModel):
    opening_cash: Decimal = Field(ge=0)


class CloseCashIn(ApiModel):
    counted_cash: Decimal = Field(ge=0)


class CashOut(ApiModel):
    id: uuid.UUID
    opened_at: datetime
    opening_cash: MoneyStr
    closed_at: datetime | None
    expected_cash: MoneyStr | None
    counted_cash: MoneyStr | None
    difference: MoneyStr | None


@router.post("/cash-sessions:open", response_model=CashOut, status_code=201)
def open_cash(
    body: OpenCashIn,
    actor: Actor = Depends(require(Perm.POS_BILL)),
    session: Session = Depends(get_session, scope="function"),
) -> Any:
    return cash.open_session(session, actor, body.opening_cash)


@router.post("/cash-sessions/{session_id}:close", response_model=CashOut)
def close_cash(
    session_id: uuid.UUID,
    body: CloseCashIn,
    actor: Actor = Depends(require(Perm.POS_BILL)),
    session: Session = Depends(get_session, scope="function"),
) -> Any:
    return cash.close_session(session, actor, session_id, body.counted_cash)


@router.get("/me/invoices/held", response_model=list[InvoiceSummary])
def held_bills(
    actor: Actor = Depends(current_actor), session: Session = Depends(get_session, scope="function")
) -> list[Any]:
    return svc.list_invoices(session, actor, "HELD", None, None, None, None, None, 50)
