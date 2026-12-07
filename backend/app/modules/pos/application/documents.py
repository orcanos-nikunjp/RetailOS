"""Build invoice documents, print them and send them on WhatsApp (POS-07, POS-08)."""

from __future__ import annotations

from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.modules.customers.application import services as customers
from app.modules.messaging.application import services as messaging
from app.modules.messaging.domain.gateway import Category
from app.modules.pos.domain.receipt import DocLine, DocTax, InvoiceDoc, render_escpos
from app.modules.pos.infrastructure.documents import render_html, render_pdf
from app.modules.pos.infrastructure.models import CreditNote, Invoice
from app.modules.settings.application.profile_query import active_profile, get_store
from app.modules.users.application import audit
from app.shared.auth.security import create_signed_token
from app.shared.config.settings import get_settings
from app.shared.kernel.actor import Actor
from app.shared.kernel.errors import DomainError
from app.shared.kernel.money import ZERO
from app.shared.printing import PrinterError, get_printer_driver
from app.shared.storage import get_storage


def feedback_url(inv: Invoice) -> str:
    token = create_signed_token("feedback", str(inv.id), days=60)
    return f"{get_settings().public_base_url}/f/{token}"


def build_doc(session: Session, inv: Invoice, duplicate: bool = False) -> InvoiceDoc:
    store = get_store(session, inv.store_id)
    profile = active_profile(session)
    tz = ZoneInfo(get_settings().timezone)
    when = (inv.paid_at or inv.created_at).astimezone(tz)
    taxes: dict[tuple[str, Decimal], list[Decimal]] = {}
    for ln in inv.lines:
        acc = taxes.setdefault((ln.hsn, Decimal(ln.gst_rate)), [ZERO, ZERO, ZERO, ZERO])
        for i, v in enumerate((ln.taxable_value, ln.cgst, ln.sgst, ln.igst)):
            acc[i] += Decimal(v)
    lines = tuple(
        DocLine(
            ln.name + (" (FREE GIFT)" if ln.is_gift else ""),
            ln.item_code,
            ln.hsn,
            Decimal(ln.qty),
            Decimal(ln.unit_price),
            Decimal(ln.line_discount) + Decimal(ln.offer_discount) + Decimal(ln.bill_discount),
            tuple(ln.offer_names),
            Decimal(ln.gst_rate),
            Decimal(ln.line_total),
        )
        for ln in inv.lines
    )
    mrp_saving = sum(
        ((Decimal(ln.mrp) - Decimal(ln.unit_price)) * Decimal(ln.qty) for ln in inv.lines if not ln.is_gift),
        ZERO,
    )
    return InvoiceDoc(
        title=profile.invoice_template.get("title", "Tax Invoice"),
        shop_name=store.name,
        shop_address=store.address,
        shop_phone=store.phone,
        gstin=store.gstin,
        number=inv.number or "DRAFT",
        date_text=f"{when:%d-%m-%Y %H:%M}",
        cashier=inv.cashier_name,
        customer_name=inv.customer_name,
        customer_gstin=inv.customer_gstin,
        lines=lines,
        taxes=tuple(DocTax(h, r, *v) for (h, r), v in sorted(taxes.items(), key=lambda kv: (kv[0][1], kv[0][0]))),
        subtotal=Decimal(inv.subtotal),
        discount_total=Decimal(inv.discount_total),
        savings=Decimal(inv.discount_total) + mrp_saving,
        tax_total=Decimal(inv.tax_total),
        round_off=Decimal(inv.round_off),
        grand_total=Decimal(inv.grand_total),
        payments=tuple((p.mode, Decimal(p.amount)) for p in inv.payments),
        change=Decimal(inv.change_given),
        footer=store.invoice_footer,
        return_policy=store.return_policy,
        feedback_url=feedback_url(inv) if inv.status == "PAID" else None,
        status_note="CANCELLED" if inv.status == "CANCELLED" else ("DUPLICATE" if duplicate else None),
    )


def build_credit_note_doc(session: Session, cn: CreditNote, inv: Invoice) -> InvoiceDoc:
    store = get_store(session, cn.store_id)
    by_line = {ln.id: ln for ln in inv.lines}
    tz = ZoneInfo(get_settings().timezone)
    lines = tuple(
        DocLine(
            by_line[c.invoice_line_id].name,
            by_line[c.invoice_line_id].item_code,
            by_line[c.invoice_line_id].hsn,
            Decimal(c.qty),
            Decimal(c.amount) / Decimal(c.qty),
            ZERO,
            (),
            Decimal(c.gst_rate),
            Decimal(c.amount),
        )
        for c in cn.lines
    )
    taxes = tuple(
        DocTax(
            by_line[c.invoice_line_id].hsn,
            Decimal(c.gst_rate),
            Decimal(c.taxable_value),
            Decimal(c.cgst),
            Decimal(c.sgst),
            Decimal(c.igst),
        )
        for c in cn.lines
    )
    return InvoiceDoc(
        title="Credit Note",
        shop_name=store.name,
        shop_address=store.address,
        shop_phone=store.phone,
        gstin=store.gstin,
        number=cn.number,
        date_text=f"{cn.created_at.astimezone(tz):%d-%m-%Y %H:%M}",
        cashier=cn.approved_by or "",
        customer_name=inv.customer_name,
        customer_gstin=inv.customer_gstin,
        lines=lines,
        taxes=taxes,
        subtotal=Decimal(cn.total),
        discount_total=ZERO,
        savings=ZERO,
        tax_total=Decimal(cn.tax_total),
        round_off=ZERO,
        grand_total=Decimal(cn.total),
        payments=((f"Refund {cn.refund_mode}", Decimal(cn.total)),),
        change=ZERO,
        footer=store.invoice_footer,
        return_policy=f"Against invoice {inv.number}. Reason: {cn.reason}",
    )


def print_doc(session: Session, actor: Actor, doc: InvoiceDoc, paper: str = "80mm") -> dict[str, str]:
    """Send to the receipt (ESC/POS) or A4 printer. A printer problem never undoes a payment."""
    store = get_store(session, actor.store_id)
    kind = "a4" if paper == "A4" else "receipt"
    printer = (store.printers or {}).get(kind)
    if not printer:
        return {"status": "NOT_CONFIGURED", "message": f"No {kind} printer set up; use browser print"}
    data = render_escpos(doc) if kind == "receipt" else render_pdf(doc)
    try:
        get_printer_driver().send(printer, data)
    except PrinterError as exc:
        return {"status": "FAILED", "message": str(exc)}
    audit.record(session, actor, "print", "invoice", doc.number, after={"paper": paper})
    return {"status": "PRINTED", "message": "Sent to printer"}


def store_pdf(session: Session, inv: Invoice) -> str:
    key = f"invoices/{inv.store_id}/{inv.id}.pdf"
    get_storage().save(key, render_pdf(build_doc(session, inv)))
    inv.pdf_key = key
    return key


def send_whatsapp(session: Session, actor: Actor | None, inv: Invoice) -> str:
    """Queue the invoice PDF on WhatsApp for customers who opted in (POS-08, WHA-02). Never blocks billing."""
    if inv.status != "PAID":
        raise DomainError("Only paid bills can be sent", code="INVOICE_NOT_PAID")
    if not inv.customer_id:
        raise DomainError("Attach a customer to send the bill", code="CUSTOMER_REQUIRED")
    customer = customers.get_customer(session, inv.customer_id)
    if not customer.mobile or not customers.has_consent(session, customer.id, "INVOICE_WA"):
        raise DomainError("Customer has not agreed to receive bills on WhatsApp", code="CONSENT_MISSING")
    key = inv.pdf_key or store_pdf(session, inv)
    store = get_store(session, inv.store_id)
    msg = messaging.enqueue(
        session,
        to_mobile=customer.mobile,
        category=Category.UTILITY,
        template="invoice_pdf",
        params=[customer.name, store.name, inv.number or "", f"{Decimal(inv.grand_total):.2f}"],
        customer_id=customer.id,
        media_key=key,
        media_name=f"{(inv.number or 'invoice').replace('/', '-')}.pdf",
        ref_type="invoice",
        ref_id=inv.id,
    )
    audit.record(session, actor, "send_whatsapp", "invoice", inv.id, after={"message_id": msg.id})
    return str(msg.id)


def html_for(session: Session, inv: Invoice) -> str:
    return render_html(build_doc(session, inv))
