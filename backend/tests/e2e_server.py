"""Backend for the Playwright end-to-end suite (retailos/e2e).

Starts a throwaway PostgreSQL cluster (or uses E2E_DATABASE_URL), migrates it, seeds a small demo clothing shop,
replaces WhatsApp, AI and printers with the same fakes the API tests use, and serves the API on port 8000.
No real external service is ever called.

Test-only routes live under /api/v1/__e2e and exist only in this process, never in the production app:
  GET  /api/v1/__e2e/otp?mobile=9876543210   latest OTP sent to that number through the fake WhatsApp gateway
  POST /api/v1/__e2e/internet?down=true       WhatsApp and AI become unreachable (journey 9); down=false restores them
  POST /api/v1/__e2e/dispatch                 run due campaigns and send queued WhatsApp messages now (the worker's job)

Run:  python -m tests.e2e_server
"""

from __future__ import annotations

import os
import random
import sys
import tempfile
from datetime import timedelta
from pathlib import Path
from typing import Any

from tests.pgcluster import start_cluster

ROOT = Path(__file__).resolve().parents[1]
TMP = Path(tempfile.mkdtemp(prefix="retailos-e2e-"))

DATABASE_URL = os.environ.get("E2E_DATABASE_URL") or start_cluster(TMP, "retailos_e2e")
os.environ.update(
    {
        "RETAILOS_DATABASE_URL": DATABASE_URL,
        "RETAILOS_ENV": "e2e",
        "RETAILOS_ARGON2_TIME": "1",
        "RETAILOS_ARGON2_MEMORY": "8192",
        "RETAILOS_DATA_DIR": str(TMP / "data"),
        "RETAILOS_BACKUP_DIR": str(TMP / "backups"),
        "RETAILOS_PUBLIC_URL": "http://localhost:5173",
        "RETAILOS_CORS": "http://localhost:5173",
    }
)

import uvicorn  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi import APIRouter, HTTPException  # noqa: E402
from sqlalchemy import select  # noqa: E402

from app.modules.ai.application import services as ai_services  # noqa: E402
from app.modules.ai.domain.provider import AIError, FakeAIProvider  # noqa: E402
from app.modules.customers.domain.rules import normalize_mobile  # noqa: E402
from app.modules.messaging.application import services as messaging_services  # noqa: E402
from app.modules.messaging.domain.gateway import FakeMessagingGateway, GatewayError  # noqa: E402
from app.modules.messaging.infrastructure.models import Message  # noqa: E402
from app.modules.settings.infrastructure.models import Store  # noqa: E402
from app.shared.db.base import configure_engine, session_factory, unit_of_work  # noqa: E402
from app.shared.kernel.ids import utcnow  # noqa: E402
from app.shared.printing import FakePrinterDriver, set_printer_driver  # noqa: E402

AI_RESPONSES: dict[str, Any] = {
    "product_description": {
        "short_name": "Blue linen shirt",
        "description": "Breathable linen-look shirt with a classic collar.",
        "attributes": {"colour": "Blue", "pattern": "Solid", "sleeve": "Full", "fit": "Regular", "occasion": "Casual"},
        "tags": ["Summer", "Linen"],
        "confidence": 0.82,
    },
    "promotion_draft": {"message": "Festive offer: 20% off on kurtas this weekend. Reply STOP to opt out."},
    "feedback_themes": {"themes": [{"theme": "Helpful staff", "sentiment": "positive", "mentions": 3}]},
    "report_plan": {
        "source": "sales",
        "metrics": ["net_sales"],
        "dimensions": ["department"],
        "filters": [],
        "date_range": {"from": "", "to": ""},
        "sort": {"field": "net_sales", "direction": "desc"},
        "limit": 10,
        "chart": "bar",
        "title": "Sales by department",
    },
}

fake_ai = FakeAIProvider(responses=dict(AI_RESPONSES))
fake_gateway = FakeMessagingGateway()
e2e = APIRouter(prefix="/api/v1/__e2e", tags=["e2e-only"])


@e2e.get("/otp")
def latest_otp(mobile: str) -> dict[str, str]:
    with session_factory()() as s:
        msg = s.scalars(
            select(Message)
            .where(Message.template == "otp_code", Message.to_mobile == normalize_mobile(mobile))
            .order_by(Message.created_at.desc())
        ).first()
    if msg is None:
        raise HTTPException(404, "No OTP sent to that number")
    return {"otp": str(msg.payload["params"][0])}


@e2e.post("/internet")
def internet(down: bool = True) -> dict[str, bool]:
    fake_ai.fail = AIError("No internet connection for AI", code="AI_UNAVAILABLE") if down else None
    fake_gateway.fail_with = GatewayError("Network is unreachable") if down else None
    return {"down": down}


@e2e.post("/dispatch")
def dispatch(ahead_seconds: int = 0) -> dict[str, int]:
    """`ahead_seconds` runs the worker as if that much time had passed, so retry back-off can be tested."""
    from app.modules.promotions.application import services as promotions
    from app.worker import consent_still_given

    now = utcnow() + timedelta(seconds=ahead_seconds)
    with unit_of_work() as session:
        promotions.run_due(session, now)
    with unit_of_work() as session:
        sent = messaging_services.dispatch_due(session, now, consent_check=consent_still_given)
    return {"sent": sent, "delivered": len(fake_gateway.sent)}


def prepare() -> None:
    configure_engine(DATABASE_URL)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    from app.seed import seed

    seed("clothing", products=24, days=3, bills_per_day=4, rng=random.Random(7))
    # Receipt and label printers on the shop network; the fake driver stands in for the hardware.
    with unit_of_work() as session:
        for store in session.scalars(select(Store)):
            store.printers = {
                kind: {"driver": "network", "host": "127.0.0.1", "port": 9100, "width_mm": width}
                for kind, width in (("receipt", 80), ("label", 50))
            }
    messaging_services.set_gateway(fake_gateway)
    ai_services.set_provider(fake_ai)
    set_printer_driver(FakePrinterDriver())


def main() -> None:
    prepare()
    from app.main import create_app

    app = create_app()
    app.include_router(e2e)
    port = int(os.environ.get("E2E_API_PORT", "8000"))
    print(f"RetailOS e2e backend on http://127.0.0.1:{port} (database {DATABASE_URL})", file=sys.stderr)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
