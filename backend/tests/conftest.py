"""Test harness.

Tests run against a real PostgreSQL (the production database), never SQLite. If TEST_DATABASE_URL is set it is
used; otherwise a throwaway cluster is started from the portable binaries (RETAILOS_PG_BIN or tools/pgsql/bin).
External systems (WhatsApp, AI, printers, file storage) are replaced by in-memory fakes.
"""

from __future__ import annotations

import os
import tempfile
import uuid
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from tests.pgcluster import start_cluster

ROOT = Path(__file__).resolve().parents[1]
_TMP = Path(tempfile.mkdtemp(prefix="retailos-test-"))


DATABASE_URL = os.environ.get("TEST_DATABASE_URL") or start_cluster(_TMP, "retailos_test")
# No test reaches Neon: drop the variables `neon env pull` writes (Neon Auth, Object Storage, pooled URLs).
for _name in [n for n in os.environ if n.startswith(("NEON_", "AWS_")) or n.startswith("DATABASE_URL")]:
    del os.environ[_name]
os.environ.update(
    {
        "RETAILOS_DATABASE_URL": DATABASE_URL,
        "RETAILOS_ENV": "test",
        "RETAILOS_ARGON2_TIME": "1",
        "RETAILOS_ARGON2_MEMORY": "8192",
        "RETAILOS_DATA_DIR": str(_TMP / "data"),
        "RETAILOS_BACKUP_DIR": str(_TMP / "backups"),
        "RETAILOS_WA_APP_SECRET": "test-app-secret",
        "RETAILOS_WA_VERIFY_TOKEN": "test-verify-token",
        "RETAILOS_PUBLIC_URL": "https://shop.test",
    }
)

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.shared.config.settings import get_settings  # noqa: E402

get_settings.cache_clear()

from app import bootstrap  # noqa: E402
from app.modules.ai.application import services as ai_services  # noqa: E402
from app.modules.ai.domain.provider import FakeAIProvider  # noqa: E402
from app.modules.messaging.application import services as messaging_services  # noqa: E402
from app.modules.messaging.domain.gateway import FakeMessagingGateway  # noqa: E402
from app.modules.users.application import services as user_services  # noqa: E402
from app.modules.users.infrastructure.models import User  # noqa: E402
from app.shared.db.base import configure_engine, session_factory  # noqa: E402
from app.shared.kernel.actor import Actor  # noqa: E402
from app.shared.kernel.ids import set_clock  # noqa: E402
from app.shared.printing import FakePrinterDriver, set_printer_driver  # noqa: E402
from app.shared.storage import LocalFileStorage, set_storage  # noqa: E402

ADMIN = {"username": "admin", "password": "Admin1234", "pin": "1234"}
EMPLOYEE = {"username": "asha", "password": "Asha12345", "pin": "5678"}

_engine = configure_engine(DATABASE_URL)
_cfg = Config(str(ROOT / "alembic.ini"))
_cfg.set_main_option("script_location", str(ROOT / "migrations"))
command.upgrade(_cfg, "head")

with _engine.connect() as _c:
    TABLES = [
        f"{s}.{t}"
        for s, t in _c.execute(
            text(
                "SELECT schemaname, tablename FROM pg_tables "
                "WHERE schemaname = ANY(:s) AND tablename <> 'alembic_version'"
            ),
            {
                "s": [
                    "core",
                    "settings",
                    "catalogue",
                    "inventory",
                    "pos",
                    "customers",
                    "users",
                    "counting",
                    "offers",
                    "feedback",
                    "promotions",
                    "messaging",
                    "reports",
                    "ai",
                ]
            },
        )
    ]


def _truncate() -> None:
    with _engine.begin() as c:
        c.execute(text(f"TRUNCATE {', '.join(TABLES)} RESTART IDENTITY CASCADE"))


def _seed() -> None:
    """A clothing shop with an admin and an employee (the default profile in the spec)."""
    with session_factory()() as s:
        bootstrap.setup(
            s,
            {
                "store": {
                    "name": "Test Fashion",
                    "address": "MG Road, Ahmedabad",
                    "gstin": "24ABCDE1234F1Z5",
                    "state_code": "24",
                    "phone": "9876543210",
                },
                "admin_username": ADMIN["username"],
                "admin_full_name": "Owner",
                "admin_password": ADMIN["password"],
                "admin_pin": ADMIN["pin"],
                "template": "clothing",
            },
        )
        admin = s.query(User).filter_by(username=ADMIN["username"]).one()
        _, employee_role = user_services.ensure_builtin_roles(s)
        user_services.create_user(
            s,
            user_services.actor_for(admin),
            {
                "username": EMPLOYEE["username"],
                "full_name": "Asha",
                "password": EMPLOYEE["password"],
                "pin": EMPLOYEE["pin"],
                "role_id": employee_role.id,
            },
        )
        s.query(User).filter_by(username=EMPLOYEE["username"]).update({"must_change_password": False})
        s.commit()


_truncate()
_seed()
from app.shared.db.models import metadata  # noqa: E402

with _engine.connect() as _c:
    SEED = {t: [dict(r._mapping) for r in _c.execute(metadata.tables[t].select())] for t in TABLES}


def _restore_seed() -> None:
    """Faster than re-running setup for every test: copy the seeded rows back (typed inserts keep JSONB)."""
    _truncate()
    with _engine.begin() as c:
        c.execute(text("SET session_replication_role = replica"))  # skip FK ordering while copying
        for t, rows in SEED.items():
            if rows:
                c.execute(metadata.tables[t].insert(), rows)
        c.execute(text("SET session_replication_role = DEFAULT"))


class Fakes:
    def __init__(self) -> None:
        self.gateway = FakeMessagingGateway()
        self.ai = FakeAIProvider()
        self.printer = FakePrinterDriver()


@pytest.fixture(autouse=True)
def fakes(tmp_path: Path) -> Iterator[Fakes]:
    _restore_seed()
    f = Fakes()
    messaging_services.set_gateway(f.gateway)
    ai_services.set_provider(f.ai)
    set_printer_driver(f.printer)
    set_storage(LocalFileStorage(tmp_path / "files"))
    for limiter in _limiters():
        limiter.reset()
    yield f
    set_clock(None)
    messaging_services.set_gateway(None)
    ai_services.set_provider(None)
    set_printer_driver(None)
    set_storage(None)
    user_services.set_identity(None)


def _limiters() -> list[Any]:
    from app import main
    from app.modules.customers.api import router as cr
    from app.modules.feedback.api import router as fr

    return [main.setup_limiter, cr.otp_limiter, cr.register_limiter, fr.feedback_limiter]


@pytest.fixture
def db() -> Iterator[Session]:
    s = session_factory()()
    try:
        yield s
        s.commit()
    finally:
        s.close()


@pytest.fixture
def client() -> TestClient:
    from app.main import app

    return TestClient(app)


def login(client: TestClient, who: dict[str, str]) -> dict[str, str]:
    r = client.post("/api/v1/auth/login", json={"username": who["username"], "password": who["password"]})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['accessToken']}"}


@pytest.fixture
def admin_h(client: TestClient) -> dict[str, str]:
    return login(client, ADMIN)


@pytest.fixture
def emp_h(client: TestClient) -> dict[str, str]:
    return login(client, EMPLOYEE)


def actor(db: Session, username: str = "admin") -> Actor:
    user = db.query(User).filter_by(username=username).one()
    return user_services.actor_for(user)


@pytest.fixture
def admin(db: Session) -> Actor:
    return actor(db, ADMIN["username"])


@pytest.fixture
def employee(db: Session) -> Actor:
    return actor(db, EMPLOYEE["username"])


def category_id(db: Session, dept_code: str = "M", cat_code: str = "SHT") -> uuid.UUID:
    from app.modules.catalogue.infrastructure.models import Category

    dept = db.query(Category).filter_by(code=dept_code, parent_id=None).one()
    return db.query(Category).filter_by(code=cat_code, parent_id=dept.id).one().id


def make_product(
    db: Session,
    admin: Actor,
    *,
    name: str = "Oxford Shirt",
    price: str = "1000",
    cost: str = "500",
    sizes: tuple[str, ...] = ("M", "L"),
    colours: tuple[str, ...] = ("Blue",),
    stock: str | None = "10",
    dept: str = "M",
    cat: str = "SHT",
    brand: str | None = "Acme",
) -> list[Any]:
    """Create a product with variants and (optionally) receive stock for each variant."""
    from app.modules.catalogue.application import services as catalogue
    from app.modules.inventory.application import services as inventory

    p = catalogue.create_product(
        db,
        admin,
        {
            "category_id": category_id(db, dept, cat),
            "name": name,
            "brand": brand,
            "variants": {
                "values": {"size": list(sizes), "colour": list(colours)},
                "cost_price": cost,
                "selling_price": price,
                "mrp": price,
            },
        },
    )
    variants = list(catalogue.get_product(db, p.id).variants)
    if stock:
        inventory.create_goods_receipt(
            db,
            admin,
            {"lines": [{"variant_id": v.id, "qty": Decimal(stock), "unit_cost": Decimal(cost)} for v in variants]},
        )
    db.commit()
    return variants
