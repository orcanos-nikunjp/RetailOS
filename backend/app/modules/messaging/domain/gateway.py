"""Provider-neutral messaging (WHA-01): the domain owns the port; adapters implement it."""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from enum import StrEnum
from typing import Any, Protocol
from zoneinfo import ZoneInfo


class Category(StrEnum):
    UTILITY = "UTILITY"  # invoices, credit notes
    MARKETING = "MARKETING"  # campaigns
    AUTHENTICATION = "AUTHENTICATION"  # OTP
    SERVICE = "SERVICE"  # feedback replies


class Status(StrEnum):
    QUEUED = "QUEUED"
    SENT = "SENT"
    DELIVERED = "DELIVERED"
    READ = "READ"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


STATUS_ORDER = {Status.QUEUED: 0, Status.SENT: 1, Status.DELIVERED: 2, Status.READ: 3}
MAX_ATTEMPTS = 5


@dataclass(frozen=True)
class Media:
    file_name: str
    content: bytes
    mime_type: str


@dataclass(frozen=True)
class OutgoingMessage:
    to: str
    template: str
    language: str
    params: Sequence[str]
    media: Media | None = None


@dataclass(frozen=True)
class TemplateInfo:
    name: str
    language: str
    category: str
    status: str


class GatewayError(Exception):
    def __init__(self, message: str, retryable: bool = True) -> None:
        super().__init__(message)
        self.retryable = retryable


class MessagingGateway(Protocol):
    def send(self, message: OutgoingMessage) -> str:
        """Send and return the provider message id. Raise GatewayError on failure."""

    def list_templates(self) -> list[TemplateInfo]: ...


@dataclass
class FakeMessagingGateway:
    """Test double: records sends; can fail on demand."""

    sent: list[OutgoingMessage] = field(default_factory=list)
    fail_with: GatewayError | None = None
    counter: int = 0

    def send(self, message: OutgoingMessage) -> str:
        if self.fail_with:
            raise self.fail_with
        self.counter += 1
        self.sent.append(message)
        return f"wamid.fake.{self.counter}"

    def list_templates(self) -> list[TemplateInfo]:
        return [
            TemplateInfo("invoice_pdf", "en", "UTILITY", "APPROVED"),
            TemplateInfo("promo_offer", "en", "MARKETING", "APPROVED"),
        ]


# ---------- rules ----------

QUIET_START, QUIET_END = time(21, 0), time(9, 0)


def next_allowed_send(now: datetime, category: Category, tz: str = "Asia/Kolkata") -> datetime:
    """Marketing messages are never sent 9 pm - 9 am shop time (PRM-03); others go immediately."""
    if category != Category.MARKETING:
        return now
    local = now.astimezone(ZoneInfo(tz))
    if QUIET_END <= local.time() < QUIET_START:
        return now
    day = local.date() if local.time() < QUIET_END else local.date() + timedelta(days=1)
    resume = datetime.combine(day, QUIET_END, tzinfo=ZoneInfo(tz))
    return resume.astimezone(now.tzinfo)


def retry_delay(attempt: int) -> timedelta:
    return timedelta(seconds=min(30 * 2 ** (attempt - 1), 3600))


def verify_signature(app_secret: str, body: bytes, header: str | None) -> bool:
    """WhatsApp webhooks carry X-Hub-Signature-256: sha256=<hmac of the raw body>."""
    if not app_secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256="))


@dataclass(frozen=True)
class StatusUpdate:
    provider_id: str
    status: Status
    at: datetime | None
    error: str | None


@dataclass(frozen=True)
class InboundText:
    from_mobile: str
    text: str


OPT_OUT_WORDS = {"STOP", "UNSUBSCRIBE", "STOP ALL", "OPT OUT", "OPTOUT"}


def is_opt_out(text: str) -> bool:
    return text.strip().upper() in OPT_OUT_WORDS


def parse_webhook(payload: Mapping[str, Any]) -> tuple[list[StatusUpdate], list[InboundText]]:
    """Parse the WhatsApp Cloud API webhook body into status updates and inbound texts."""
    statuses: list[StatusUpdate] = []
    texts: list[InboundText] = []
    mapping = {
        "sent": Status.SENT,
        "delivered": Status.DELIVERED,
        "read": Status.READ,
        "failed": Status.FAILED,
    }
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for st in value.get("statuses", []):
                status = mapping.get(st.get("status", ""))
                if status is None:
                    continue
                ts = st.get("timestamp")
                at = datetime.fromtimestamp(int(ts), tz=ZoneInfo("UTC")) if ts else None
                errors = st.get("errors") or []
                err = "; ".join(str(e.get("title") or e.get("message") or e.get("code")) for e in errors) or None
                statuses.append(StatusUpdate(str(st.get("id")), status, at, err))
            for msg in value.get("messages", []):
                body = (msg.get("text") or {}).get("body") or (msg.get("button") or {}).get("text") or ""
                if msg.get("from"):
                    texts.append(InboundText(str(msg["from"]), body))
    return statuses, texts
