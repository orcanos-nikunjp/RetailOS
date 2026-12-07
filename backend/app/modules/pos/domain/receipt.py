"""Invoice document model and ESC/POS rendering for 80 mm thermal printers (POS-07)."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from app.shared.kernel.money import format_inr

ESC, GS = b"\x1b", b"\x1d"
INIT = ESC + b"@"
BOLD_ON, BOLD_OFF = ESC + b"E\x01", ESC + b"E\x00"
ALIGN_LEFT, ALIGN_CENTER = ESC + b"a\x00", ESC + b"a\x01"
DOUBLE_ON, DOUBLE_OFF = GS + b"!\x11", GS + b"!\x00"
CUT = GS + b"V\x41\x03"
WIDTH = 48  # characters per line at font A on 80 mm paper


@dataclass(frozen=True)
class DocLine:
    name: str
    item_code: str
    hsn: str
    qty: Decimal
    unit_price: Decimal
    discount: Decimal
    offer_names: tuple[str, ...]
    gst_rate: Decimal
    amount: Decimal


@dataclass(frozen=True)
class DocTax:
    hsn: str
    rate: Decimal
    taxable: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal


@dataclass(frozen=True)
class InvoiceDoc:
    title: str
    shop_name: str
    shop_address: str
    shop_phone: str
    gstin: str | None
    number: str
    date_text: str
    cashier: str
    customer_name: str | None
    customer_gstin: str | None
    lines: tuple[DocLine, ...]
    taxes: tuple[DocTax, ...]
    subtotal: Decimal
    discount_total: Decimal
    savings: Decimal
    tax_total: Decimal
    round_off: Decimal
    grand_total: Decimal
    payments: tuple[tuple[str, Decimal], ...]
    change: Decimal
    footer: str
    return_policy: str
    feedback_url: str | None = None
    status_note: str | None = None
    extra: tuple[str, ...] = field(default=())


def _cols(left: str, right: str, width: int = WIDTH) -> str:
    space = width - len(right)
    return left[: max(space - 1, 0)].ljust(space) + right


def _qr(data: str) -> bytes:
    payload = data.encode("ascii", "replace")
    store_len = len(payload) + 3
    return (
        GS
        + b"(k\x04\x001A2\x00"  # model 2
        + GS
        + b"(k\x03\x001C\x06"  # module size 6
        + GS
        + b"(k\x03\x001E\x31"  # error correction M
        + GS
        + b"(k"
        + bytes([store_len % 256, store_len // 256])
        + b"1P0"
        + payload
        + GS
        + b"(k\x03\x001Q0"
    )


def render_escpos(doc: InvoiceDoc) -> bytes:
    out = bytearray(INIT + ALIGN_CENTER + BOLD_ON + DOUBLE_ON)

    def emit(s: str = "") -> None:
        out.extend((s + "\n").encode("ascii", "replace"))

    emit(doc.shop_name)
    out.extend(DOUBLE_OFF + BOLD_OFF)
    for line in doc.shop_address.splitlines():
        emit(line)
    if doc.shop_phone:
        emit(f"Ph: {doc.shop_phone}")
    if doc.gstin:
        emit(f"GSTIN: {doc.gstin}")
    out.extend(BOLD_ON)
    emit(doc.title)
    out.extend(BOLD_OFF)
    if doc.status_note:
        emit(f"*** {doc.status_note} ***")
    out.extend(ALIGN_LEFT)
    emit(_cols(f"No: {doc.number}", doc.date_text))
    emit(f"Cashier: {doc.cashier}")
    if doc.customer_name:
        emit(f"Customer: {doc.customer_name}")
    if doc.customer_gstin:
        emit(f"Cust GSTIN: {doc.customer_gstin}")
    emit("-" * WIDTH)
    emit(_cols("Item / HSN  Qty x Rate", "Amount"))
    emit("-" * WIDTH)
    for ln in doc.lines:
        emit(ln.name[:WIDTH])
        qty = f"{ln.qty.normalize():f}"
        emit(_cols(f" {ln.item_code} {ln.hsn} {qty} x {format_inr(ln.unit_price)}", format_inr(ln.amount)))
        if ln.discount > 0:
            label = ", ".join(ln.offer_names) or "Discount"
            emit(_cols(f"  {label}"[: WIDTH - 12], f"-{format_inr(ln.discount)}"))
    emit("-" * WIDTH)
    emit(_cols("Subtotal", format_inr(doc.subtotal)))
    if doc.discount_total > 0:
        emit(_cols("Discounts", f"-{format_inr(doc.discount_total)}"))
    emit(_cols("GST included", format_inr(doc.tax_total)))
    if doc.round_off != 0:
        emit(_cols("Round off", format_inr(doc.round_off)))
    out.extend(BOLD_ON + DOUBLE_ON)
    emit(_cols("TOTAL", format_inr(doc.grand_total), WIDTH // 2))
    out.extend(DOUBLE_OFF + BOLD_OFF)
    for mode, amount in doc.payments:
        emit(_cols(f"Paid {mode}", format_inr(amount)))
    if doc.change > 0:
        emit(_cols("Change", format_inr(doc.change)))
    if doc.savings > 0:
        emit(f"You saved Rs {format_inr(doc.savings)} today!")
    emit("-" * WIDTH)
    emit("GST summary")
    emit(_cols("HSN   Rate  Taxable", "CGST   SGST   IGST"))
    for t in doc.taxes:
        emit(
            _cols(
                f"{t.hsn:<6}{t.rate.normalize():f}%  {format_inr(t.taxable)}",
                f"{format_inr(t.cgst)} {format_inr(t.sgst)} {format_inr(t.igst)}",
            )
        )
    for extra in doc.extra:
        emit(extra)
    emit("-" * WIDTH)
    out.extend(ALIGN_CENTER)
    for line in doc.return_policy.splitlines():
        emit(line)
    emit(doc.footer)
    if doc.feedback_url:
        emit("Rate your visit:")
        out.extend(_qr(doc.feedback_url))
    out.extend(b"\n\n\n" + CUT)
    return bytes(out)


def test_page_escpos(shop_name: str) -> bytes:
    return (
        INIT
        + ALIGN_CENTER
        + BOLD_ON
        + f"{shop_name}\nPrinter test OK\n".encode("ascii", "replace")
        + BOLD_OFF
        + b"\n\n"
        + CUT
    )
