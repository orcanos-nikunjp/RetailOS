"""Background worker: sends queued messages, runs campaigns and the nightly backup.

Run with `python -m app.worker`. Uses Postgres row locks (SKIP LOCKED), so more than one worker is safe.
"""

from __future__ import annotations

import logging
import signal
import time
from datetime import datetime, timedelta
from types import FrameType
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.modules.customers.application.services import has_consent
from app.modules.customers.domain.rules import PURPOSE_INVOICE, PURPOSE_PROMO
from app.modules.messaging.application import services as messaging
from app.modules.messaging.domain.gateway import Category
from app.modules.messaging.infrastructure.models import Message
from app.modules.promotions.application import services as promotions
from app.modules.settings.application import backups
from app.shared.config.settings import get_settings
from app.shared.db import models as _models  # noqa: F401
from app.shared.db.base import unit_of_work
from app.shared.kernel.ids import utcnow

log = logging.getLogger("retailos.worker")
TICK_SECONDS = 5
CAMPAIGN_EVERY = timedelta(minutes=5)
BACKUP_HOUR_LOCAL = 2


def consent_still_given(session: Session, msg: Message) -> bool:
    """Consent is checked again at send time, so a STOP between queueing and sending is honoured (WHA-05)."""
    if msg.customer_id is None or msg.category in (Category.SERVICE.value, Category.AUTHENTICATION.value):
        return True
    purpose = PURPOSE_PROMO if msg.category == Category.MARKETING.value else PURPOSE_INVOICE
    if msg.category == Category.UTILITY.value and msg.ref_type != "invoice":
        return True
    return has_consent(session, msg.customer_id, purpose)


class Worker:
    def __init__(self) -> None:
        self.running = True
        self.last_campaign_run: datetime | None = None
        self.last_backup_day: str | None = None

    def stop(self, *_: object) -> None:
        self.running = False

    def tick(self, now: datetime | None = None) -> None:
        now = now or utcnow()
        with unit_of_work() as session:
            sent = messaging.dispatch_due(session, now, consent_check=consent_still_given)
            if sent:
                log.info("messages sent", extra={"count": sent})
        if self.last_campaign_run is None or now - self.last_campaign_run >= CAMPAIGN_EVERY:
            with unit_of_work() as session:
                promotions.run_due(session, now)
            self.last_campaign_run = now
        local = now.astimezone(ZoneInfo(get_settings().timezone))
        day = local.date().isoformat()
        if local.hour >= BACKUP_HOUR_LOCAL and self.last_backup_day != day:
            with unit_of_work() as session:
                status = backups.latest_status(session)
                last = status.get("lastBackupAt")
                if not last or str(last)[:10] < day or status.get("status") != "OK":
                    b = backups.run_backup(session, None)
                    log.info("backup finished", extra={"status": b.status})
            self.last_backup_day = day

    def run(self) -> None:
        signal.signal(signal.SIGINT, self._signal)
        signal.signal(signal.SIGTERM, self._signal)
        log.info("worker started")
        while self.running:
            try:
                self.tick()
            except Exception:  # keep the worker alive; the next tick retries
                log.exception("worker tick failed")
            time.sleep(TICK_SECONDS)

    def _signal(self, _signum: int, _frame: FrameType | None) -> None:
        self.stop()


if __name__ == "__main__":
    from app.main import configure_logging

    configure_logging()
    Worker().run()
