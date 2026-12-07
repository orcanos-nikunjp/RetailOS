"""Settings use cases: shop details, business profile, integrations, printers (SET-01..04, SET-06)."""

from __future__ import annotations

import json
import uuid
from decimal import Decimal
from importlib import resources
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.catalogue.application import services as catalogue
from app.modules.catalogue.domain.item_code import CodeFormat
from app.modules.catalogue.domain.tax import parse_slabs, validate_rate
from app.modules.settings.infrastructure.models import BusinessProfile, Integration, Store
from app.modules.users.application import audit
from app.shared.auth import security
from app.shared.kernel.actor import Actor
from app.shared.kernel.errors import DomainError, NotFound
from app.shared.printing import PrinterError, get_printer_driver

TEMPLATES = {"clothing", "grocery", "watches", "icecream"}
PROFILE_FIELDS = [
    "business_type",
    "name",
    "tax_regime",
    "units",
    "feature_flags",
    "code_format",
    "invoice_template",
    "terminology",
    "size_charts",
    "enabled_modules",
]
STORE_FIELDS = [
    "name",
    "address",
    "gstin",
    "state_code",
    "phone",
    "invoice_prefix",
    "credit_note_prefix",
    "invoice_footer",
    "return_policy",
    "fy_start_month",
    "printers",
]
INTEGRATION_KINDS = {"whatsapp", "ai"}


def load_template(name: str) -> dict[str, Any]:
    if name not in TEMPLATES:
        raise NotFound(f"Unknown template {name}", code="TEMPLATE_NOT_FOUND")
    text = resources.files("app.modules.settings").joinpath(f"templates/{name}.json").read_text("utf-8")
    data: dict[str, Any] = json.loads(text)
    return data


def _validate_profile(data: dict[str, Any]) -> None:
    for key in ("business_type", "name", "code_format", "tax_regime"):
        if not data.get(key):
            raise DomainError(f"Profile is missing '{key}'", code="INVALID_PROFILE")
    CodeFormat.from_dict(data["code_format"])
    validate_rate(Decimal(str(data["tax_regime"].get("default_gst_rate", "0"))))
    for rule in data["tax_regime"].get("price_rules", []):
        parse_slabs(rule["slabs"])
    if not data.get("units"):
        raise DomainError("Profile needs at least one unit", code="INVALID_PROFILE")


def apply_profile(session: Session, actor: Actor | None, data: dict[str, Any]) -> BusinessProfile:
    """Activate a profile (from a template or an imported file) and create its catalogue."""
    _validate_profile(data)
    current = session.scalar(select(BusinessProfile).where(BusinessProfile.is_active.is_(True)))
    before = audit.snapshot(current, PROFILE_FIELDS) if current else None
    if current is None:
        current = BusinessProfile(business_type=data["business_type"], name=data["name"])
        session.add(current)
    for f in PROFILE_FIELDS:
        if f in data:
            setattr(current, f, data[f])
    current.is_active = True
    session.flush()
    catalogue.import_catalogue(session, actor, data)
    audit.record(
        session,
        actor,
        "apply_profile",
        "business_profile",
        current.id,
        before=before,
        after=audit.snapshot(current, PROFILE_FIELDS),
    )
    return current


def update_profile(session: Session, actor: Actor, profile: BusinessProfile, data: dict[str, Any]) -> BusinessProfile:
    merged = {**audit.snapshot(profile, PROFILE_FIELDS), **{k: v for k, v in data.items() if v is not None}}
    _validate_profile(merged)
    before = audit.snapshot(profile, PROFILE_FIELDS)
    for f in PROFILE_FIELDS:
        if f in data and data[f] is not None:
            setattr(profile, f, data[f])
    profile.updated_by = actor.user_id
    session.flush()
    audit.record(
        session,
        actor,
        "update",
        "business_profile",
        profile.id,
        before=before,
        after=audit.snapshot(profile, PROFILE_FIELDS),
    )
    return profile


def get_profile_entity(session: Session) -> BusinessProfile:
    p = session.scalar(select(BusinessProfile).where(BusinessProfile.is_active.is_(True)))
    if p is None:
        raise NotFound("No business profile is set up yet", code="PROFILE_NOT_CONFIGURED")
    return p


def export_profile(session: Session) -> dict[str, Any]:
    p = get_profile_entity(session)
    return {
        **audit.snapshot(p, PROFILE_FIELDS),
        **catalogue.export_catalogue(session),
        "format": "retailos-profile/1",
    }


# ---------- store ----------


def get_store(session: Session, store_id: uuid.UUID) -> Store:
    store = session.get(Store, store_id)
    if store is None:
        raise NotFound("Store not found", code="STORE_NOT_FOUND")
    return store


def create_store(session: Session, data: dict[str, Any]) -> Store:
    store = Store(**{k: v for k, v in data.items() if k in STORE_FIELDS or k == "id"})
    session.add(store)
    session.flush()
    return store


def update_store(session: Session, actor: Actor, store: Store, data: dict[str, Any]) -> Store:
    if data.get("gstin") and len(data["gstin"]) != 15:
        raise DomainError("GSTIN must be 15 characters", code="INVALID_GSTIN")
    if data.get("fy_start_month") is not None and not 1 <= int(data["fy_start_month"]) <= 12:
        raise DomainError("Financial year start month must be 1-12", code="INVALID_FY_MONTH")
    before = audit.snapshot(store, STORE_FIELDS)
    for f in STORE_FIELDS:
        if f in data and data[f] is not None:
            setattr(store, f, data[f].upper() if f == "gstin" else data[f])
    store.updated_by = actor.user_id
    session.flush()
    audit.record(session, actor, "update", "store", store.id, before=before, after=audit.snapshot(store, STORE_FIELDS))
    return store


# ---------- integrations (secrets encrypted at rest, never returned) ----------


def get_integration(session: Session, kind: str) -> Integration | None:
    return session.scalar(select(Integration).where(Integration.kind == kind))


def integration_secret(session: Session, kind: str) -> str | None:
    integ = get_integration(session, kind)
    if integ is None or not integ.enabled or not integ.secret_encrypted:
        return None
    return security.decrypt(integ.secret_encrypted)


def save_integration(
    session: Session, actor: Actor, kind: str, enabled: bool, config: dict[str, Any], secret: str | None
) -> Integration:
    if kind not in INTEGRATION_KINDS:
        raise NotFound("Unknown integration", code="INTEGRATION_NOT_FOUND")
    integ = get_integration(session, kind) or Integration(kind=kind)
    before = {"enabled": integ.enabled, "config": integ.config} if integ.id else None
    integ.enabled = enabled
    integ.config = config
    if secret:
        integ.secret_encrypted = security.encrypt(secret)
    session.add(integ)
    session.flush()
    audit.record(
        session,
        actor,
        "update",
        "integration",
        kind,
        before=before,
        after={"enabled": enabled, "config": config, "secret_changed": bool(secret)},
    )
    return integ


# ---------- printers ----------


def test_print(session: Session, actor: Actor, store: Store, printer_kind: str) -> None:
    from app.modules.pos.domain.receipt import test_page_escpos

    printer = (store.printers or {}).get(printer_kind)
    if not printer:
        raise DomainError(f"No {printer_kind} printer is configured", code="PRINTER_NOT_CONFIGURED")
    try:
        get_printer_driver().send(printer, test_page_escpos(store.name))
    except PrinterError as exc:
        raise DomainError(str(exc), code="PRINTER_UNREACHABLE") from exc
    audit.record(session, actor, "test_print", "printer", printer_kind)
