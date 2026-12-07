"""Report exports: CSV, Excel and PDF (RPT-07)."""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Sequence
from typing import Any

from openpyxl import Workbook


def to_csv(columns: Sequence[str], rows: Sequence[Sequence[Any]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(columns)
    for row in rows:
        # Neutralise spreadsheet formula injection in text cells.
        writer.writerow(["'" + v if isinstance(v, str) and v[:1] in "=+-@" and not _numeric(v) else v for v in row])
    return buf.getvalue().encode("utf-8-sig")


def _numeric(v: str) -> bool:
    try:
        float(v)
        return True
    except ValueError:
        return False


def to_xlsx(title: str, columns: Sequence[str], rows: Sequence[Sequence[Any]]) -> bytes:
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = (title or "Report")[:31]
    ws.append(list(columns))
    for row in rows:
        ws.append([_cell(v) for v in row])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


NUMBER = re.compile(r"^-?(0|[1-9]\d*)(\.\d+)?$")


def _cell(v: Any) -> Any:
    """Numbers become numeric cells (codes with leading zeros stay text); formulas are neutralised."""
    if isinstance(v, str):
        if NUMBER.match(v):
            return float(v) if "." in v else int(v)
        if v[:1] in "=+-@":
            return "'" + v
    return v


def to_pdf(title: str, columns: Sequence[str], rows: Sequence[Sequence[Any]]) -> bytes:
    from fpdf import FPDF

    pdf = FPDF(orientation="L", format="A4")
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(0, 8, title.encode("latin-1", "replace").decode("latin-1"), new_x="LMARGIN", new_y="NEXT")
    width = (pdf.w - 20) / max(len(columns), 1)
    pdf.set_font("Helvetica", "B", 8)
    for c in columns:
        pdf.cell(width, 6, str(c)[:24], border="B")
    pdf.ln()
    pdf.set_font("Helvetica", size=8)
    for row in rows[:2000]:
        for v in row:
            pdf.cell(width, 5, ("" if v is None else str(v))[:28].encode("latin-1", "replace").decode("latin-1"))
        pdf.ln()
    buf = io.BytesIO()
    pdf.output(buf)
    return buf.getvalue()
