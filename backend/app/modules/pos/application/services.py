"""Billing use cases (POS-01..13): scan-to-bill, discounts with approval, offers, GST, pay, hold, cancel, returns."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.modules.catalogue.application import services as catalogue
from app.modules.catalogue.domain.tax import parse_slabs
from app.modules.customers.application import services as customers
from app.modules.customers.domain.rules import PURPOSE_INVOICE
from app.modules.inventory.application import services as inventory
from app.modules.inventory.domain.ledger import MovementType
from app.modules.offers.application import services as offers
from app.modules.offers.domain.engine import CartItem, OfferResult
from app.modules.pos.domain.billing import (
    BillCalc,
    Discount,
    DiscountKind,
    LineInput,
    PaymentInput,
    calculate,
    exceeds_limit,
    manual_line_discount,
    prorate,
    validate_payments,
)
from app.modules.pos.domain.numbering import format_number
from app.modules.pos.infrastructure.models import (
    CreditNote,
    CreditNoteLine,
    DocumentSequence,
    Invoice,
    InvoiceLine,
    Payment,
)
from app.modules.settings.application.profile_query import get_store
from app.modules.users.application import audit
from app.modules.users.application.services import authorize
from app.shared.config.settings import get_settings
from app.shared.kernel.actor import Actor, Perm
from app.shared.kernel.errors import DomainError, NotFound
from app.shared.kernel.ids import financial_year, utcnow
from app.shared.kernel.money import ZERO, money, qty

EDITABLE = {"DRAFT", "HELD"}


# ---------- loading ----------


def get_invoice(session: Session, invoice_id: uuid.UUID, actor: Actor | None = None) -> Invoice:
    inv = session.get(Invoice, invoice_id)
    if inv is None or (actor is not None and inv.store_id != actor.store_id):
        raise NotFound("Invoice not found", code="INVOICE_NOT_FOUND")
    return inv


def _editable(session: Session, invoice_id: uuid.UUID, actor: Actor) -> Invoice:
    inv = session.scalars(select(Invoice).where(Invoice.id == invoice_id).with_for_update()).one_or_none()
    if inv is None or inv.store_id != actor.store_id:
        raise NotFound("Invoice not found", code="INVOICE_NOT_FOUND")
    if inv.status not in EDITABLE:
        raise DomainError("This bill is already paid or cancelled", code="INVOICE_LOCKED")
    if inv.status == "HELD":
        inv.status, inv.held_at = "DRAFT", None
    return inv


def create_draft(session: Session, actor: Actor, customer_id: uuid.UUID | None = None) -> Invoice:
    inv = Invoice(
        store_id=actor.store_id,
        cashier_id=actor.user_id,
        cashier_name=actor.username,
        status="DRAFT",
        created_by=actor.user_id,
    )
    inv.lines, inv.payments = [], []
    session.add(inv)
    session.flush()
    if customer_id:
        set_customer(session, actor, inv.id, customer_id)
    return inv


# ---------- calculation ----------


def _line_input(line: InvoiceLine) -> LineInput:
    md = line.manual_discount
    return LineInput(
        line.id,
        Decimal(line.qty),
        Decimal(line.unit_price),
        Decimal(line.base_gst_rate),
        parse_slabs(line.tax_slabs or []),
        Discount(DiscountKind(md["kind"]), Decimal(str(md["value"]))) if md else None,
    )


def _cart_item(line: InvoiceLine) -> CartItem:
    return CartItem(
        line.id,
        line.variant_id,
        line.product_id,
        line.department_id,
        tuple(uuid.UUID(str(c)) for c in line.category_path),
        line.brand,
        Decimal(line.qty),
        Decimal(line.unit_price),
        manual_line_discount(_line_input(line)),
    )


def _sync_gifts(session: Session, inv: Invoice, result: OfferResult) -> None:
    wanted = {variant_id: offer_id for offer_id, variant_id in result.gifts}
    for line in [ln for ln in inv.lines if ln.is_gift and ln.variant_id not in wanted]:
        inv.lines.remove(line)
    have = {ln.variant_id for ln in inv.lines if ln.is_gift}
    for variant_id, offer_id in wanted.items():
        if variant_id not in have:
            line = _new_line(session, inv, variant_id, Decimal("1"))
            line.is_gift, line.unit_price, line.offer_ids = True, ZERO, [str(offer_id)]
            inv.lines.append(line)


def recalculate(session: Session, inv: Invoice) -> BillCalc:
    return _recalc(session, inv)[0]


def _recalc(session: Session, inv: Invoice) -> tuple[BillCalc, OfferResult]:
    """Re-evaluate offers and taxes for an editable bill and copy the results onto the lines."""
    store = get_store(session, inv.store_id)
    inv.interstate = bool(inv.place_of_supply and inv.place_of_supply != store.state_code)
    sellable = [ln for ln in inv.lines if not ln.is_gift]
    result = offers.evaluate_cart(session, [_cart_item(ln) for ln in sellable], inv.customer_id, inv.coupon_codes)
    _sync_gifts(session, inv, result)
    payable = [ln for ln in inv.lines if not ln.is_gift]
    bd = inv.bill_discount
    calc = calculate(
        [_line_input(ln) for ln in payable],
        {ln.id: result.line_discount(ln.id) for ln in payable},
        Discount(DiscountKind(bd["kind"]), Decimal(str(bd["value"]))) if bd else None,
        inv.interstate,
        {ln.id: ln.hsn for ln in payable},
    )
    names = {a.offer_id: a.name for a in result.applied}
    for ln in inv.lines:
        if ln.is_gift:
            ln.line_discount = ln.offer_discount = ln.bill_discount = ln.taxable_value = ZERO
            ln.cgst = ln.sgst = ln.igst = ln.line_total = ZERO
            ln.gst_rate = Decimal(ln.base_gst_rate)
            ln.offer_names = [names.get(uuid.UUID(str(o)), "Free gift") for o in ln.offer_ids]
            continue
        c = calc.line(ln.id)
        ln.line_discount, ln.offer_discount, ln.bill_discount = (
            c.line_discount,
            c.offer_discount,
            c.bill_discount,
        )
        ln.taxable_value, ln.gst_rate, ln.cgst, ln.sgst, ln.igst = (
            c.taxable_value,
            c.gst_rate,
            c.cgst,
            c.sgst,
            c.igst,
        )
        ln.line_total = c.net
        ids = result.line_offer_ids(ln.id)
        ln.offer_ids, ln.offer_names = [str(i) for i in ids], [names[i] for i in ids]
    inv.subtotal, inv.line_discount_total = calc.subtotal, calc.line_discount_total
    inv.offer_discount_total, inv.bill_discount_total = calc.offer_discount_total, calc.bill_discount_total
    inv.discount_total, inv.taxable_total, inv.tax_total = (
        calc.discount_total,
        calc.taxable_total,
        calc.tax_total,
    )
    inv.round_off, inv.grand_total = calc.round_off, calc.grand_total
    inv.offers_applied = [
        {"offerId": str(a.offer_id), "name": a.name, "amount": f"{a.amount:.2f}"} for a in result.applied
    ]
    session.flush()
    return calc, result


# ---------- lines ----------


def _new_line(session: Session, inv: Invoice, variant_id: uuid.UUID, quantity: Decimal) -> InvoiceLine:
    info = catalogue.variant_info(session, variant_id)
    if not info.is_active:
        raise DomainError(f"{info.item_code} is no longer sold", code="ITEM_INACTIVE")
    return InvoiceLine(
        invoice_id=inv.id,
        position=len(inv.lines),
        variant_id=info.variant_id,
        product_id=info.product_id,
        department_id=info.department_id,
        category_id=info.category_id,
        category_path=[str(c) for c in info.category_path],
        brand=info.brand,
        item_code=info.item_code,
        name=info.name,
        variant_attributes=info.variant_attributes,
        hsn=info.hsn,
        qty=qty(quantity),
        unit_price=info.selling_price,
        list_price=info.selling_price,
        mrp=info.mrp,
        cost_price=info.cost_price,
        base_gst_rate=info.gst_rate,
        tax_slabs=[
            {"max_taxable": str(s.max_taxable) if s.max_taxable is not None else None, "rate": str(s.rate)}
            for s in info.slabs
        ],
    )


def add_line(
    session: Session,
    actor: Actor,
    invoice_id: uuid.UUID,
    *,
    variant_id: uuid.UUID | None = None,
    barcode: str | None = None,
    quantity: Decimal = Decimal("1"),
) -> Invoice:
    """Scan or pick an item; scanning the same item again increases its quantity (POS-01)."""
    inv = _editable(session, invoice_id, actor)
    if barcode:
        variant = catalogue.find_by_barcode(session, barcode)
        if variant is None:
            raise NotFound("Unknown barcode", code="ITEM_NOT_FOUND", barcode=barcode)
        variant_id = variant.id
    if variant_id is None:
        raise DomainError("Scan a barcode or choose an item", code="ITEM_REQUIRED")
    if quantity <= 0:
        raise DomainError("Quantity must be more than zero", code="INVALID_QUANTITY")
    existing = next(
        (
            ln
            for ln in inv.lines
            if ln.variant_id == variant_id
            and not ln.is_gift
            and ln.unit_price == ln.list_price
            and not ln.manual_discount
        ),
        None,
    )
    if existing:
        existing.qty = qty(Decimal(existing.qty) + quantity)
    else:
        inv.lines.append(_new_line(session, inv, variant_id, quantity))
    recalculate(session, inv)
    return inv


def _check_discount_limit(
    session: Session, actor: Actor, inv: Invoice, base: Decimal, amount: Decimal, pin: str | None
) -> None:
    limit = actor.max_discount_pct if actor.has(Perm.POS_DISCOUNT) else ZERO
    if exceeds_limit(base, amount, limit):
        approver = authorize(session, actor, Perm.POS_OVERRIDE, pin)
        if approver.user_id != actor.user_id:
            inv.discount_approved_by = approver.username
        audit.record(
            session,
            actor,
            "discount_override",
            "invoice",
            inv.id,
            after={"amount": amount, "base": base, "limit_pct": limit, "approved_by": approver.username},
        )


def update_line(
    session: Session,
    actor: Actor,
    invoice_id: uuid.UUID,
    line_id: uuid.UUID,
    data: dict[str, Any],
    pin: str | None,
) -> Invoice:
    inv = _editable(session, invoice_id, actor)
    line = next((ln for ln in inv.lines if ln.id == line_id and not ln.is_gift), None)
    if line is None:
        raise NotFound("Line not found", code="LINE_NOT_FOUND")
    if data.get("qty") is not None:
        if Decimal(str(data["qty"])) <= 0:
            raise DomainError("Quantity must be more than zero", code="INVALID_QUANTITY")
        line.qty = qty(Decimal(str(data["qty"])))
    if data.get("unit_price") is not None:
        new_price = money(Decimal(str(data["unit_price"])))
        if new_price != Decimal(line.unit_price):
            if new_price <= 0 or new_price > Decimal(line.mrp):
                raise DomainError("Price must be above zero and not above MRP", code="INVALID_PRICE")
            approver = authorize(session, actor, Perm.POS_OVERRIDE, pin)
            audit.record(
                session,
                actor,
                "price_override",
                "invoice_line",
                line.id,
                before={"unit_price": line.unit_price},
                after={"unit_price": new_price, "approved_by": approver.username},
            )
            line.unit_price = new_price
    if "discount" in data:
        d = data["discount"]
        if d is None:
            line.manual_discount = None
        else:
            disc = Discount(DiscountKind(d["kind"]), Decimal(str(d["value"])))
            gross = money(Decimal(line.qty) * Decimal(line.unit_price))
            _check_discount_limit(session, actor, inv, gross, disc.amount_on(gross), pin)
            line.manual_discount = {"kind": disc.kind.value, "value": str(disc.value)}
    recalculate(session, inv)
    return inv


def remove_line(session: Session, actor: Actor, invoice_id: uuid.UUID, line_id: uuid.UUID) -> Invoice:
    inv = _editable(session, invoice_id, actor)
    line = next((ln for ln in inv.lines if ln.id == line_id and not ln.is_gift), None)
    if line is None:
        raise NotFound("Line not found", code="LINE_NOT_FOUND")
    inv.lines.remove(line)
    for pos, ln in enumerate(inv.lines):
        ln.position = pos
    recalculate(session, inv)
    return inv


def set_bill_discount(
    session: Session,
    actor: Actor,
    invoice_id: uuid.UUID,
    kind: str | None,
    value: Decimal | None,
    pin: str | None,
) -> Invoice:
    inv = _editable(session, invoice_id, actor)
    if kind is None or value is None or value == 0:
        inv.bill_discount = None
    else:
        disc = Discount(DiscountKind(kind), value)
        inv.bill_discount = None
        recalculate(session, inv)
        base = sum((Decimal(ln.line_total) for ln in inv.lines), ZERO)
        _check_discount_limit(session, actor, inv, base, disc.amount_on(base), pin)
        inv.bill_discount = {"kind": disc.kind.value, "value": str(value)}
    recalculate(session, inv)
    return inv


def set_coupons(session: Session, actor: Actor, invoice_id: uuid.UUID, codes: Sequence[str]) -> Invoice:
    inv = _editable(session, invoice_id, actor)
    clean = list(dict.fromkeys(c.strip().upper() for c in codes if c.strip()))
    for code in clean:
        offers.resolve_coupon(session, code)
    inv.coupon_codes = clean
    recalculate(session, inv)
    return inv


def set_customer(session: Session, actor: Actor, invoice_id: uuid.UUID, customer_id: uuid.UUID | None) -> Invoice:
    """Attach a customer by id (looked up by mobile in the UI) or bill as walk-in (POS-03)."""
    inv = _editable(session, invoice_id, actor)
    if customer_id is None:
        inv.customer_id = inv.customer_name = inv.customer_gstin = inv.place_of_supply = None
    else:
        c = customers.get_customer(session, customer_id)
        inv.customer_id, inv.customer_name, inv.customer_gstin = c.id, c.name, c.gstin
        inv.place_of_supply = c.state_code
    recalculate(session, inv)
    return inv


def hold(session: Session, actor: Actor, invoice_id: uuid.UUID) -> Invoice:
    inv = _editable(session, invoice_id, actor)
    if not inv.lines:
        raise DomainError("Nothing to hold on an empty bill", code="INVOICE_EMPTY")
    inv.status, inv.held_at = "HELD", utcnow()
    return inv


def resume(session: Session, actor: Actor, invoice_id: uuid.UUID) -> Invoice:
    inv = _editable(session, invoice_id, actor)
    recalculate(session, inv)
    return inv


def discard(session: Session, actor: Actor, invoice_id: uuid.UUID) -> None:
    inv = _editable(session, invoice_id, actor)
    session.delete(inv)


# ---------- numbering ----------


def next_number(session: Session, store_id: uuid.UUID, kind: str, prefix: str, fy_start_month: int) -> tuple[str, str]:
    local_day = utcnow().astimezone(ZoneInfo(get_settings().timezone)).date()
    fy = financial_year(local_day, fy_start_month)
    stmt = (
        insert(DocumentSequence)
        .values(store_id=store_id, fy=fy, kind=kind, last_value=1)
        .on_conflict_do_update(
            index_elements=["store_id", "fy", "kind"], set_={"last_value": DocumentSequence.last_value + 1}
        )
        .returning(DocumentSequence.last_value)
    )
    seq = int(session.execute(stmt).scalar_one())
    return format_number(prefix, fy, seq), fy


# ---------- payment ----------


def pay(session: Session, actor: Actor, invoice_id: uuid.UUID, payments: Sequence[PaymentInput]) -> Invoice:
    """Close the bill: payments, number, stock, offers, customer stats in ONE transaction (NFR-05)."""
    inv = _editable(session, invoice_id, actor)
    if not [ln for ln in inv.lines if not ln.is_gift]:
        raise DomainError("Add at least one item before payment", code="INVOICE_EMPTY")
    _, offer_result = _recalc(session, inv)
    change = validate_payments(payments, Decimal(inv.grand_total))
    for p in payments:
        if p.mode == "STORE_CREDIT":
            if not inv.customer_id:
                raise DomainError("Attach the customer to use store credit", code="CUSTOMER_REQUIRED")
            customers.change_store_credit(session, actor, inv.customer_id, -p.amount, f"invoice {inv.id}")
        if p.mode == "CREDIT_NOTE":
            _redeem_credit_note(session, actor, p.reference, p.amount)
    store = get_store(session, inv.store_id)
    inv.number, inv.fy = next_number(session, store.id, "INV", store.invoice_prefix, store.fy_start_month)
    allow_negative = inventory.allow_negative_stock(session)
    for ln in inv.lines:
        inventory.record_movement(
            session,
            actor,
            variant_id=ln.variant_id,
            store_id=inv.store_id,
            change=-Decimal(ln.qty),
            type=MovementType.SALE,
            ref_type="invoice",
            ref_id=inv.id,
            allow_negative=allow_negative,
        )
    offers.record_redemptions(
        session, offer_result, inv.id, inv.customer_id, inv.coupon_codes, Decimal(inv.grand_total)
    )
    if inv.customer_id:
        customers.record_purchase(session, inv.customer_id, Decimal(inv.grand_total))
    inv.payments = [
        Payment(invoice_id=inv.id, mode=p.mode, amount=money(p.amount), reference=p.reference, tendered=p.tendered)
        for p in payments
    ]
    inv.change_given = change
    inv.status, inv.paid_at = "PAID", utcnow()
    session.flush()
    audit.record(
        session,
        actor,
        "pay",
        "invoice",
        inv.id,
        after={
            "number": inv.number,
            "grand_total": inv.grand_total,
            "discount_total": inv.discount_total,
            "payments": [{"mode": p.mode, "amount": p.amount} for p in payments],
            "discount_approved_by": inv.discount_approved_by,
        },
    )
    return inv


def _redeem_credit_note(session: Session, actor: Actor, number: str | None, amount: Decimal) -> None:
    cn = session.scalars(
        select(CreditNote)
        .where(CreditNote.number == (number or ""), CreditNote.store_id == actor.store_id)
        .with_for_update()
    ).one_or_none()
    if cn is None or cn.refund_mode != "CREDIT_NOTE":
        raise DomainError("Credit note not found or not redeemable", code="CREDIT_NOTE_INVALID")
    balance = Decimal(cn.total) - Decimal(cn.redeemed_amount)
    if amount > balance:
        raise DomainError(f"Credit note balance is only {balance}", code="CREDIT_NOTE_INSUFFICIENT")
    cn.redeemed_amount = Decimal(cn.redeemed_amount) + amount


# ---------- cancel ----------


def cancel(session: Session, actor: Actor, invoice_id: uuid.UUID, reason: str, pin: str | None) -> Invoice:
    """Same-day cancellation with a reason and admin PIN; the bill stays visible as CANCELLED (POS-12)."""
    if not reason or len(reason.strip()) < 3:
        raise DomainError("Enter a reason for cancelling", code="REASON_REQUIRED")
    inv = session.scalars(select(Invoice).where(Invoice.id == invoice_id).with_for_update()).one_or_none()
    if inv is None or inv.store_id != actor.store_id:
        raise NotFound("Invoice not found", code="INVOICE_NOT_FOUND")
    if inv.status != "PAID" or inv.paid_at is None:
        raise DomainError("Only paid bills can be cancelled", code="INVOICE_NOT_PAID")
    tz = ZoneInfo(get_settings().timezone)
    if inv.paid_at.astimezone(tz).date() != utcnow().astimezone(tz).date():
        raise DomainError(
            "Bills can only be cancelled on the same day; use a return instead", code="CANCEL_WINDOW_PASSED"
        )
    if session.scalar(select(CreditNote.id).where(CreditNote.original_invoice_id == inv.id)):
        raise DomainError("This bill has returns; it can't be cancelled", code="INVOICE_HAS_RETURNS")
    approver = authorize(session, actor, Perm.POS_CANCEL, pin)
    for ln in inv.lines:
        inventory.record_movement(
            session,
            actor,
            variant_id=ln.variant_id,
            store_id=inv.store_id,
            change=Decimal(ln.qty),
            type=MovementType.RETURN,
            ref_type="invoice_cancel",
            ref_id=inv.id,
            reason="Bill cancelled",
        )
    offers.reverse_redemptions(session, inv.id)
    if inv.customer_id:
        customers.reverse_purchase(session, inv.customer_id, Decimal(inv.grand_total))
        for p in inv.payments:
            if p.mode == "STORE_CREDIT":
                customers.change_store_credit(session, actor, inv.customer_id, Decimal(p.amount), "bill cancelled")
    inv.status, inv.cancelled_at = "CANCELLED", utcnow()
    inv.cancelled_by, inv.cancel_reason = approver.username, reason.strip()
    audit.record(
        session,
        actor,
        "cancel",
        "invoice",
        inv.id,
        before={"status": "PAID"},
        after={"status": "CANCELLED", "reason": inv.cancel_reason, "approved_by": approver.username},
    )
    return inv


# ---------- returns ----------

REFUND_MODES = {"CASH", "UPI", "CARD", "STORE_CREDIT", "CREDIT_NOTE", "ORIGINAL"}


def create_credit_note(
    session: Session,
    actor: Actor,
    invoice_id: uuid.UUID,
    lines: Sequence[dict[str, Any]],
    reason: str,
    refund_mode: str,
    pin: str | None,
) -> CreditNote:
    """Return items against the original invoice; stock comes back and a credit note is issued (POS-11)."""
    if refund_mode not in REFUND_MODES:
        raise DomainError("Unknown refund mode", code="INVALID_REFUND_MODE")
    if not lines:
        raise DomainError("Choose the items being returned", code="RETURN_EMPTY")
    approver = authorize(session, actor, Perm.POS_RETURN, pin)
    inv = session.scalars(select(Invoice).where(Invoice.id == invoice_id).with_for_update()).one_or_none()
    if inv is None or inv.store_id != actor.store_id:
        raise NotFound("Invoice not found", code="INVOICE_NOT_FOUND")
    if inv.status != "PAID":
        raise DomainError("Only paid bills can be returned against", code="INVOICE_NOT_PAID")
    if refund_mode == "ORIGINAL":
        modes = {p.mode for p in inv.payments}
        refund_mode = modes.pop() if len(modes) == 1 and modes <= {"CASH", "UPI", "CARD"} else "CASH"
    if refund_mode == "STORE_CREDIT" and not inv.customer_id:
        raise DomainError("Store credit needs a customer on the bill", code="CUSTOMER_REQUIRED")
    by_id = {ln.id: ln for ln in inv.lines}
    store = get_store(session, inv.store_id)
    number, fy = next_number(session, store.id, "CN", store.credit_note_prefix, store.fy_start_month)
    cn = CreditNote(
        store_id=inv.store_id,
        number=number,
        fy=fy,
        original_invoice_id=inv.id,
        customer_id=inv.customer_id,
        reason=reason,
        refund_mode=refund_mode,
        total=ZERO,
        approved_by=approver.username,
        created_by=actor.user_id,
    )
    cn.lines = []
    for item in lines:
        line = by_id.get(uuid.UUID(str(item["invoice_line_id"])))
        if line is None:
            raise NotFound("Line is not on this invoice", code="LINE_NOT_FOUND")
        q = qty(Decimal(str(item["qty"])))
        available = Decimal(line.qty) - Decimal(line.returned_qty)
        if q <= 0 or q > available:
            raise DomainError(
                f"Only {available.normalize():f} of {line.item_code} can be returned",
                code="RETURN_QTY_EXCEEDED",
            )
        full = Decimal(line.qty)
        cn.lines.append(
            CreditNoteLine(
                invoice_line_id=line.id,
                variant_id=line.variant_id,
                qty=q,
                amount=prorate(Decimal(line.line_total), q, full),
                taxable_value=prorate(Decimal(line.taxable_value), q, full),
                gst_rate=line.gst_rate,
                cgst=prorate(Decimal(line.cgst), q, full),
                sgst=prorate(Decimal(line.sgst), q, full),
                igst=prorate(Decimal(line.igst), q, full),
            )
        )
        line.returned_qty = Decimal(line.returned_qty) + q
        inventory.record_movement(
            session,
            actor,
            variant_id=line.variant_id,
            store_id=inv.store_id,
            change=q,
            type=MovementType.RETURN,
            ref_type="credit_note",
            ref_id=cn.id,
            reason=reason,
        )
    cn.total = sum((ln.amount for ln in cn.lines), ZERO)
    cn.taxable_total = sum((ln.taxable_value for ln in cn.lines), ZERO)
    cn.tax_total = sum((ln.cgst + ln.sgst + ln.igst for ln in cn.lines), ZERO)
    session.add(cn)
    session.flush()
    if refund_mode == "STORE_CREDIT" and inv.customer_id:
        customers.change_store_credit(session, actor, inv.customer_id, Decimal(cn.total), f"credit note {number}")
    if inv.customer_id:
        customers.reverse_purchase(session, inv.customer_id, Decimal(cn.total))
    audit.record(
        session,
        actor,
        "create",
        "credit_note",
        cn.id,
        after={
            "number": number,
            "invoice": inv.number,
            "total": cn.total,
            "refund_mode": refund_mode,
            "approved_by": approver.username,
        },
    )
    return cn


def get_credit_note(session: Session, actor: Actor, cn_id: uuid.UUID) -> CreditNote:
    cn = session.get(CreditNote, cn_id)
    if cn is None or cn.store_id != actor.store_id:
        raise NotFound("Credit note not found", code="CREDIT_NOTE_NOT_FOUND")
    return cn


# ---------- listing ----------


def list_invoices(
    session: Session,
    actor: Actor,
    status: str | None,
    q: str | None,
    customer_id: uuid.UUID | None,
    date_from: datetime | None,
    date_to: datetime | None,
    after_id: uuid.UUID | None,
    limit: int,
) -> list[Invoice]:
    stmt = select(Invoice).where(Invoice.store_id == actor.store_id)
    if not actor.has(Perm.REPORTS_ALL) and not q:
        stmt = stmt.where(Invoice.cashier_id == actor.user_id)
    if status:
        stmt = stmt.where(Invoice.status == status)
    if q:
        stmt = stmt.where(Invoice.number.ilike(f"%{q}%"))
    if customer_id:
        stmt = stmt.where(Invoice.customer_id == customer_id)
    if date_from:
        stmt = stmt.where(Invoice.created_at >= date_from)
    if date_to:
        stmt = stmt.where(Invoice.created_at < date_to)
    if after_id:
        stmt = stmt.where(Invoice.id < after_id)
    return list(session.scalars(stmt.order_by(Invoice.id.desc()).limit(limit)))


def wants_whatsapp(session: Session, inv: Invoice) -> bool:
    return bool(inv.customer_id and customers.has_consent(session, inv.customer_id, PURPOSE_INVOICE))
