from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Header, Response, UploadFile
from pydantic import Field
from pydantic.alias_generators import to_camel
from sqlalchemy.orm import Session

from app.modules.ai.application import services as ai
from app.modules.settings.application import backups
from app.modules.settings.application import services as svc
from app.modules.users.api.deps import current_actor, require
from app.modules.users.application.services import verify_own_pin
from app.shared.api.http import check_if_match, set_etag
from app.shared.api.schemas import ApiModel
from app.shared.db.base import get_session
from app.shared.kernel.actor import Actor, Perm
from app.shared.kernel.errors import DomainError
from app.shared.storage import get_storage

router = APIRouter(tags=["settings"])


class PrinterConfig(ApiModel):
    driver: Literal["network", "browser"] = "network"
    host: str | None = Field(default=None, max_length=120)
    port: int = Field(default=9100, ge=1, le=65535)
    width_mm: int = Field(default=80, ge=50, le=120)


class StoreIn(ApiModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    address: str | None = Field(default=None, max_length=500)
    gstin: str | None = Field(default=None, min_length=15, max_length=15)
    state_code: str | None = Field(default=None, pattern=r"^\d{2}$")
    phone: str | None = Field(default=None, max_length=20)
    invoice_prefix: str | None = Field(default=None, pattern=r"^[A-Z0-9-]{1,20}$")
    credit_note_prefix: str | None = Field(default=None, pattern=r"^[A-Z0-9-]{1,20}$")
    invoice_footer: str | None = Field(default=None, max_length=500)
    return_policy: str | None = Field(default=None, max_length=500)
    fy_start_month: int | None = Field(default=None, ge=1, le=12)
    printers: dict[str, PrinterConfig] | None = None


class StoreOut(ApiModel):
    id: uuid.UUID
    name: str
    address: str
    gstin: str | None
    state_code: str
    phone: str
    logo_key: str | None
    invoice_prefix: str
    credit_note_prefix: str
    invoice_footer: str
    return_policy: str
    fy_start_month: int
    printers: dict[str, Any]
    version: int


@router.get("/settings/store", response_model=StoreOut)
def get_store(
    response: Response,
    actor: Actor = Depends(current_actor),
    session: Session = Depends(get_session, scope="function"),
) -> Any:
    store = svc.get_store(session, actor.store_id)
    set_etag(response, store.version)
    return store


@router.put("/settings/store", response_model=StoreOut)
def update_store(
    body: StoreIn,
    response: Response,
    if_match: str | None = Header(default=None),
    actor: Actor = Depends(require(Perm.SETTINGS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> Any:
    store = svc.get_store(session, actor.store_id)
    check_if_match(if_match, store.version)
    data = body.model_dump(exclude_unset=True)
    store = svc.update_store(session, actor, store, data)
    session.flush()
    set_etag(response, store.version)
    return store


@router.post("/settings/store/logo", response_model=StoreOut)
def upload_logo(
    file: UploadFile = File(...),
    actor: Actor = Depends(require(Perm.SETTINGS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> Any:
    if file.content_type not in ("image/png", "image/jpeg"):
        raise DomainError("Upload a PNG or JPEG logo", code="INVALID_IMAGE")
    data = file.file.read(1024 * 1024 + 1)
    if len(data) > 1024 * 1024:
        raise DomainError("Logo must be 1 MB or smaller", code="IMAGE_TOO_LARGE")
    store = svc.get_store(session, actor.store_id)
    key = f"store/{store.id}/logo.{'png' if file.content_type == 'image/png' else 'jpg'}"
    get_storage().save(key, data)
    store.logo_key = key
    return store


@router.post("/settings/printers/{kind}:test", status_code=204)
def test_printer(
    kind: Literal["receipt", "label", "a4"],
    actor: Actor = Depends(require(Perm.SETTINGS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> Response:
    svc.test_print(session, actor, svc.get_store(session, actor.store_id), kind)
    return Response(status_code=204)


# ---------- business profile ----------


def _profile_out(p: Any) -> dict[str, Any]:
    """Top-level keys in camelCase like the rest of the API; nested profile data is returned as stored."""
    return {"id": str(p.id), "version": p.version, **{to_camel(k): getattr(p, k) for k in svc.PROFILE_FIELDS}}


@router.get("/settings/business-profile")
def get_profile(
    response: Response,
    _: Actor = Depends(current_actor),
    session: Session = Depends(get_session, scope="function"),
) -> dict[str, Any]:
    p = svc.get_profile_entity(session)
    set_etag(response, p.version)
    return _profile_out(p)


class ProfilePatch(ApiModel):
    name: str | None = None
    tax_regime: dict[str, Any] | None = None
    units: list[Any] | None = None
    feature_flags: dict[str, Any] | None = None
    code_format: dict[str, Any] | None = None
    invoice_template: dict[str, Any] | None = None
    terminology: dict[str, Any] | None = None
    size_charts: dict[str, Any] | None = None
    enabled_modules: list[Any] | None = None


@router.put("/settings/business-profile")
def update_profile(
    body: ProfilePatch,
    response: Response,
    if_match: str | None = Header(default=None),
    actor: Actor = Depends(require(Perm.SETTINGS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> dict[str, Any]:
    p = svc.get_profile_entity(session)
    check_if_match(if_match, p.version)
    p = svc.update_profile(session, actor, p, body.model_dump(exclude_unset=True))
    session.flush()
    set_etag(response, p.version)
    return _profile_out(p)


@router.get("/settings/business-profile/templates")
def templates(_: Actor = Depends(current_actor)) -> list[dict[str, str]]:
    out = []
    for name in sorted(svc.TEMPLATES):
        t = svc.load_template(name)
        out.append({"key": name, "name": t["name"], "businessType": t["business_type"]})
    return out


class ApplyIn(ApiModel):
    template: str | None = None
    profile: dict[str, Any] | None = None


@router.post("/settings/business-profile:apply")
def apply(
    body: ApplyIn,
    actor: Actor = Depends(require(Perm.SETTINGS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> dict[str, Any]:
    """Pick a ready template or import an exported profile file (SET-02/03)."""
    if bool(body.template) == bool(body.profile):
        raise DomainError("Send either a template name or a profile", code="INVALID_PROFILE")
    data = svc.load_template(body.template) if body.template else (body.profile or {})
    p = svc.apply_profile(session, actor, data)
    return {"id": str(p.id), "businessType": p.business_type, "name": p.name}


@router.post("/settings/business-profile:import")
def import_profile(
    body: dict[str, Any],
    actor: Actor = Depends(require(Perm.SETTINGS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> dict[str, Any]:
    """Import a profile file exported from another installation (SET-03). The body is the exported JSON."""
    if not body:
        raise DomainError("The profile file is empty", code="INVALID_PROFILE")
    p = svc.apply_profile(session, actor, body)
    return {"id": str(p.id), "businessType": p.business_type, "name": p.name}


@router.get("/settings/business-profile:export")
def export(
    _: Actor = Depends(require(Perm.SETTINGS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> dict[str, Any]:
    return svc.export_profile(session)


# ---------- integrations ----------


class IntegrationIn(ApiModel):
    enabled: bool
    config: dict[str, Any] = {}
    secret: str | None = Field(default=None, max_length=4000, description="Write-only; never returned")


class IntegrationOut(ApiModel):
    kind: str
    enabled: bool
    config: dict[str, Any]
    has_secret: bool


@router.get("/settings/integrations/{kind}", response_model=IntegrationOut)
def get_integration(
    kind: Literal["whatsapp", "ai"],
    _: Actor = Depends(require(Perm.SETTINGS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> IntegrationOut:
    integ = svc.get_integration(session, kind)
    if integ is None:
        return IntegrationOut(kind=kind, enabled=False, config={}, has_secret=False)
    return IntegrationOut(
        kind=kind, enabled=integ.enabled, config=integ.config, has_secret=bool(integ.secret_encrypted)
    )


@router.put("/settings/integrations/{kind}", response_model=IntegrationOut)
def save_integration(
    kind: Literal["whatsapp", "ai"],
    body: IntegrationIn,
    actor: Actor = Depends(require(Perm.SETTINGS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> IntegrationOut:
    integ = svc.save_integration(session, actor, kind, body.enabled, body.config, body.secret)
    return IntegrationOut(
        kind=kind, enabled=integ.enabled, config=integ.config, has_secret=bool(integ.secret_encrypted)
    )


@router.get("/settings/ai/status")
def ai_status(
    _: Actor = Depends(require(Perm.SETTINGS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> dict[str, Any]:
    return ai.status(session)


@router.get("/settings/ai/calls")
def ai_calls(
    _: Actor = Depends(require(Perm.SETTINGS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> list[dict[str, Any]]:
    return [
        {
            "at": c.at.isoformat(),
            "feature": c.feature,
            "model": c.model,
            "status": c.status,
            "inputTokens": c.tokens_in,
            "outputTokens": c.tokens_out,
            "errorCode": c.error_code,
            "costUsd": str(c.cost),
            "latencyMs": c.latency_ms,
        }
        for c in ai.recent_calls(session)
    ]


# ---------- backups ----------


class BackupOut(ApiModel):
    id: uuid.UUID
    started_at: datetime
    finished_at: datetime | None
    status: str
    file_name: str | None
    size_bytes: int | None
    verified: bool
    error: str | None


class RestoreIn(ApiModel):
    confirm: str = Field(description="Type RESTORE to confirm")


@router.get("/backups", response_model=list[BackupOut])
def list_backups(
    _: Actor = Depends(require(Perm.SETTINGS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> list[Any]:
    return backups.list_backups(session)


@router.get("/backups/status")
def backup_status(
    _: Actor = Depends(require(Perm.SETTINGS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> dict[str, object]:
    return backups.latest_status(session)


@router.post("/backups", response_model=BackupOut, status_code=201)
def run_backup(
    actor: Actor = Depends(require(Perm.SETTINGS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> Any:
    return backups.run_backup(session, actor)


@router.post("/backups/{backup_id}:restore", status_code=202)
def restore(
    backup_id: uuid.UUID,
    body: RestoreIn,
    x_approval_pin: str | None = Header(default=None),
    actor: Actor = Depends(require(Perm.SETTINGS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> dict[str, str]:
    """Replaces all data with the backup. Needs the typed confirmation and the admin's PIN (SET-05)."""
    if body.confirm != "RESTORE":
        raise DomainError("Type RESTORE to confirm", code="CONFIRMATION_REQUIRED")
    if not x_approval_pin:
        raise DomainError("Enter your PIN to restore", code="APPROVAL_REQUIRED")
    verify_own_pin(session, actor, x_approval_pin)
    backups.restore(session, actor, backup_id)
    return {"status": "RESTORED"}
