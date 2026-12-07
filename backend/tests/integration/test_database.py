"""Database-level guarantees on real PostgreSQL: migrations match the models, atomic numbering, read-only reporting."""

from __future__ import annotations

import threading
from decimal import Decimal as D

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from app.modules.pos.application import services as pos
from app.modules.pos.domain.billing import PaymentInput
from app.shared.db.base import get_engine, session_factory
from tests.conftest import ROOT, actor, make_product


def test_migrations_match_models():
    """Fails if someone changes a model without writing a migration."""
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    command.check(cfg)


@pytest.mark.req("POS-07")
def test_concurrent_bills_get_unique_gapless_numbers(db, admin):
    variants = make_product(db, admin, stock="50")
    drafts = []
    for _ in range(6):
        inv = pos.create_draft(db, admin, None)
        pos.add_line(db, admin, inv.id, variant_id=variants[0].id, barcode=None, quantity=D("1"))
        drafts.append(inv.id)
    db.commit()
    numbers: list[str] = []
    errors: list[Exception] = []

    def pay(invoice_id):
        with session_factory()() as s:
            try:
                inv = pos.pay(s, actor(s), invoice_id, [PaymentInput("CASH", D("1000"))])
                numbers.append(inv.number)
                s.commit()
            except Exception as exc:  # collected and asserted below
                errors.append(exc)

    threads = [threading.Thread(target=pay, args=(i,)) for i in drafts]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert not errors, errors
    assert sorted(n[-6:] for n in numbers) == [f"{i:06d}" for i in range(1, 7)]


@pytest.mark.req("RPT-05")
def test_reporting_role_is_read_only():
    with get_engine().connect() as conn, conn.begin():
        conn.execute(text("SET LOCAL ROLE retailos_reporter"))
        assert conn.execute(text("SELECT count(*) FROM reports.v_invoices")).scalar() == 0
        with pytest.raises(Exception, match="permission denied"):
            conn.execute(text('SELECT password_hash FROM users."user"'))


def test_ledger_and_balance_agree(db, admin):
    from app.modules.inventory.infrastructure.models import StockBalance, StockMovement

    make_product(db, admin, stock="7")
    db.commit()
    for bal in db.query(StockBalance):
        total = sum(m.qty for m in db.query(StockMovement).filter_by(variant_id=bal.variant_id, store_id=bal.store_id))
        assert total == bal.on_hand
