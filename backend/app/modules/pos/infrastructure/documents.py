"""Invoice rendering for A4/PDF: one HTML template (browser print and WeasyPrint) with an fpdf2 fallback
for machines without the Pango libraries WeasyPrint needs."""

from __future__ import annotations

import html
import io
from datetime import UTC, datetime

from app.modules.pos.domain.receipt import InvoiceDoc
from app.shared.kernel.money import format_inr


def render_html(doc: InvoiceDoc) -> str:
    e = html.escape
    customer_gstin = f" &middot; GSTIN {e(doc.customer_gstin)}" if doc.customer_gstin else ""
    rows = "".join(
        f"<tr><td>{e(ln.name)}<br><small>{e(ln.item_code)}"
        f"{' &middot; ' + e(', '.join(ln.offer_names)) if ln.offer_names else ''}</small></td>"
        f"<td>{e(ln.hsn)}</td><td class=r>{ln.qty.normalize():f}</td><td class=r>{format_inr(ln.unit_price)}</td>"
        f"<td class=r>{format_inr(ln.discount)}</td><td class=r>{ln.gst_rate.normalize():f}%</td>"
        f"<td class=r>{format_inr(ln.amount)}</td></tr>"
        for ln in doc.lines
    )
    taxes = "".join(
        f"<tr><td>{e(t.hsn)}</td><td class=r>{t.rate.normalize():f}%</td><td class=r>{format_inr(t.taxable)}</td>"
        f"<td class=r>{format_inr(t.cgst)}</td><td class=r>{format_inr(t.sgst)}</td>"
        f"<td class=r>{format_inr(t.igst)}</td></tr>"
        for t in doc.taxes
    )
    pays = "".join(f"<div>{e(m)}: Rs {format_inr(a)}</div>" for m, a in doc.payments)
    status = f"<p class=status>{e(doc.status_note)}</p>" if doc.status_note else ""
    feedback = f"<p>Rate your visit: {e(doc.feedback_url)}</p>" if doc.feedback_url else ""
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{e(doc.number)}</title>
<style>
body{{font-family:Arial,Helvetica,sans-serif;font-size:12px;margin:24px;color:#111}}
h1{{font-size:18px;margin:0}} table{{width:100%;border-collapse:collapse;margin-top:12px}}
th,td{{border-bottom:1px solid #ccc;padding:4px;text-align:left;vertical-align:top}} .r{{text-align:right}}
.totals td{{border:none}} .status{{color:#b00;font-weight:bold;font-size:16px}}
</style></head><body>
<h1>{e(doc.shop_name)}</h1><div>{e(doc.shop_address)}</div><div>Ph: {e(doc.shop_phone)}
{(" &middot; GSTIN: " + e(doc.gstin)) if doc.gstin else ""}</div>
<h2>{e(doc.title)}</h2>{status}
<div>Invoice: <b>{e(doc.number)}</b> &middot; Date: {e(doc.date_text)} &middot; Cashier: {e(doc.cashier)}</div>
<div>Customer: {e(doc.customer_name or "Walk-in")}{customer_gstin}</div>
<table><thead><tr><th>Item</th><th>HSN</th><th class=r>Qty</th><th class=r>Rate</th><th class=r>Discount</th>
<th class=r>GST</th><th class=r>Amount</th></tr></thead><tbody>{rows}</tbody></table>
<table class=totals>
<tr><td>Subtotal</td><td class=r>{format_inr(doc.subtotal)}</td></tr>
<tr><td>Discounts</td><td class=r>-{format_inr(doc.discount_total)}</td></tr>
<tr><td>GST included</td><td class=r>{format_inr(doc.tax_total)}</td></tr>
<tr><td>Round off</td><td class=r>{format_inr(doc.round_off)}</td></tr>
<tr><td><b>Total</b></td><td class=r><b>Rs {format_inr(doc.grand_total)}</b></td></tr></table>
{pays}<p>You saved Rs {format_inr(doc.savings)}</p>
<h3>GST summary</h3><table><thead><tr><th>HSN</th><th class=r>Rate</th><th class=r>Taxable</th><th class=r>CGST</th>
<th class=r>SGST</th><th class=r>IGST</th></tr></thead><tbody>{taxes}</tbody></table>
<p>{e(doc.return_policy)}</p><p>{e(doc.footer)}</p>{feedback}
</body></html>"""


def render_pdf(doc: InvoiceDoc) -> bytes:
    try:
        from weasyprint import HTML  # type: ignore[import-untyped, import-not-found, unused-ignore]

        result: bytes = HTML(string=render_html(doc)).write_pdf()
        return result
    except ImportError, OSError:
        return _render_pdf_fpdf(doc)


def _txt(value: str) -> str:
    return value.encode("latin-1", "replace").decode("latin-1")


def _render_pdf_fpdf(doc: InvoiceDoc) -> bytes:
    from fpdf import FPDF

    pdf = FPDF(format="A4")
    pdf.set_creation_date(datetime(2000, 1, 1, tzinfo=UTC))  # fixed, so output is reproducible
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 8, _txt(doc.shop_name), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", size=9)
    for line in [doc.shop_address, f"Ph: {doc.shop_phone}" + (f"  GSTIN: {doc.gstin}" if doc.gstin else "")]:
        pdf.multi_cell(0, 5, _txt(line), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(
        0,
        8,
        _txt(doc.title + (f"  ({doc.status_note})" if doc.status_note else "")),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.set_font("Helvetica", size=9)
    pdf.cell(
        0,
        5,
        _txt(f"Invoice {doc.number}   Date {doc.date_text}   Cashier {doc.cashier}"),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.cell(0, 5, _txt(f"Customer: {doc.customer_name or 'Walk-in'}"), new_x="LMARGIN", new_y="NEXT")
    widths = (70, 18, 14, 22, 20, 14, 26)
    pdf.set_font("Helvetica", "B", 9)
    for w, h in zip(widths, ("Item", "HSN", "Qty", "Rate", "Disc", "GST", "Amount"), strict=True):
        pdf.cell(w, 6, h, border="B")
    pdf.ln()
    pdf.set_font("Helvetica", size=9)
    for ln in doc.lines:
        cells = (
            ln.name[:40],
            ln.hsn,
            f"{ln.qty.normalize():f}",
            format_inr(ln.unit_price),
            format_inr(ln.discount),
            f"{ln.gst_rate.normalize():f}%",
            format_inr(ln.amount),
        )
        for w, c in zip(widths, cells, strict=True):
            pdf.cell(w, 6, _txt(c))
        pdf.ln()
    pdf.ln(2)
    for label, value in (
        ("Subtotal", doc.subtotal),
        ("Discounts", -doc.discount_total),
        ("GST included", doc.tax_total),
        ("Round off", doc.round_off),
        ("TOTAL", doc.grand_total),
    ):
        pdf.cell(150, 6, label)
        pdf.cell(34, 6, format_inr(value), align="R", new_x="LMARGIN", new_y="NEXT")
    for mode, amount in doc.payments:
        pdf.cell(0, 5, _txt(f"Paid {mode}: {format_inr(amount)}"), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    pdf.set_font("Helvetica", "B", 9)
    pdf.cell(0, 6, "GST summary", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", size=9)
    for t in doc.taxes:
        pdf.cell(
            0,
            5,
            _txt(
                f"HSN {t.hsn}  {t.rate.normalize():f}%  taxable {format_inr(t.taxable)}  "
                f"CGST {format_inr(t.cgst)}  SGST {format_inr(t.sgst)}  IGST {format_inr(t.igst)}"
            ),
            new_x="LMARGIN",
            new_y="NEXT",
        )
    pdf.ln(2)
    pdf.multi_cell(0, 5, _txt(doc.return_policy), new_x="LMARGIN", new_y="NEXT")
    pdf.multi_cell(0, 5, _txt(doc.footer), new_x="LMARGIN", new_y="NEXT")
    if doc.feedback_url:
        pdf.multi_cell(0, 5, _txt(f"Rate your visit: {doc.feedback_url}"), new_x="LMARGIN", new_y="NEXT")
    buf = io.BytesIO()
    pdf.output(buf)
    return buf.getvalue()
