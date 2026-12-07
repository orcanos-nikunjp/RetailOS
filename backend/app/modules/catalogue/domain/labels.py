"""Barcode label rendering as TSPL commands for 50 x 25 mm thermal label printers (INV-07)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from app.shared.kernel.money import format_inr


@dataclass(frozen=True)
class LabelData:
    shop_name: str
    item_code: str
    barcode: str
    short_name: str
    attributes: str  # e.g. "L / Blue"
    price: Decimal
    mrp: Decimal
    copies: int


def _q(text: str) -> str:
    return text.replace('"', "'")[:32]


def render_tspl(labels: Sequence[LabelData], width_mm: int = 50, height_mm: int = 25) -> bytes:
    out: list[str] = [f"SIZE {width_mm} mm,{height_mm} mm", "GAP 2 mm,0", "DIRECTION 1", "CODEPAGE UTF-8"]
    for lab in labels:
        if lab.copies <= 0:
            continue
        price = f"Rs {format_inr(lab.price)}"
        if lab.mrp > lab.price:
            price += f"  MRP {format_inr(lab.mrp)}"
        out += [
            "CLS",
            f'TEXT 10,6,"1",0,1,1,"{_q(lab.shop_name)}"',
            f'TEXT 10,24,"2",0,1,1,"{_q(lab.short_name)}"',
            f'BARCODE 10,48,"128",60,1,0,2,2,"{_q(lab.barcode)}"',
            f'TEXT 10,138,"1",0,1,1,"{_q(lab.attributes)}"',
            f'TEXT 10,158,"2",0,1,1,"{_q(price)}"',
            f"PRINT {lab.copies},1",
        ]
    return ("\r\n".join(out) + "\r\n").encode("utf-8")
