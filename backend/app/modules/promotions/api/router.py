from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, UploadFile
from pydantic import Field
from sqlalchemy.orm import Session

from app.modules.ai.application import services as ai
from app.modules.promotions.application import services as svc
from app.modules.settings.application.profile_query import get_store
from app.modules.users.api.deps import require
from app.modules.users.application import audit
from app.shared.api.schemas import ApiModel
from app.shared.db.base import get_session
from app.shared.kernel.actor import Actor, Perm
from app.shared.kernel.errors import DomainError
from app.shared.storage import get_storage

router = APIRouter(tags=["promotions"])

MAX_MEDIA_BYTES = 5 * 1024 * 1024


class CampaignIn(ApiModel):
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["MANUAL", "BIRTHDAY", "ANNIVERSARY", "WINBACK"] = "MANUAL"
    audience_segment_id: uuid.UUID | None = None
    template: str = Field(default="promotion", min_length=1, max_length=80)
    message_text: str = Field(default="", max_length=700)
    offer_id: uuid.UUID | None = None
    winback_days: int | None = Field(default=None, ge=7, le=730)


class CampaignOut(ApiModel):
    id: uuid.UUID
    name: str
    kind: str
    audience_segment_id: uuid.UUID | None
    template: str
    message_text: str
    media_key: str | None
    offer_id: uuid.UUID | None
    winback_days: int | None
    scheduled_at: datetime | None
    status: str
    started_at: datetime | None
    finished_at: datetime | None


class ScheduleIn(ApiModel):
    at: datetime | None = None


class DraftIn(ApiModel):
    brief: str = Field(min_length=3, max_length=500)


@router.get("/campaigns", response_model=list[CampaignOut])
def list_campaigns(
    _: Actor = Depends(require(Perm.PROMOTIONS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> list[Any]:
    return svc.list_campaigns(session)


@router.post("/campaigns", response_model=CampaignOut, status_code=201)
def create(
    body: CampaignIn,
    actor: Actor = Depends(require(Perm.PROMOTIONS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> Any:
    return svc.create(session, actor, body.model_dump())


@router.get("/campaigns/{campaign_id}", response_model=CampaignOut)
def get(
    campaign_id: uuid.UUID,
    _: Actor = Depends(require(Perm.PROMOTIONS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> Any:
    return svc.get_campaign(session, campaign_id)


@router.post("/campaigns/{campaign_id}/media", response_model=CampaignOut)
def upload_media(
    campaign_id: uuid.UUID,
    file: UploadFile = File(...),
    actor: Actor = Depends(require(Perm.PROMOTIONS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> Any:
    c = svc.get_campaign(session, campaign_id)
    if c.status != "DRAFT":
        raise DomainError("Only draft campaigns can be changed", code="CAMPAIGN_LOCKED")
    if file.content_type not in ("image/jpeg", "image/png"):
        raise DomainError("Upload a JPEG or PNG image", code="INVALID_IMAGE")
    data = file.file.read(MAX_MEDIA_BYTES + 1)
    if len(data) > MAX_MEDIA_BYTES:
        raise DomainError("Image must be 5 MB or smaller", code="IMAGE_TOO_LARGE")
    ext = "png" if file.content_type == "image/png" else "jpg"
    key = f"campaigns/{c.id}.{ext}"
    get_storage().save(key, data)
    c.media_key = key
    audit.record(session, actor, "upload_media", "campaign", c.id)
    return c


@router.post("/campaigns/{campaign_id}:schedule", response_model=CampaignOut)
def schedule(
    campaign_id: uuid.UUID,
    body: ScheduleIn | None = None,
    actor: Actor = Depends(require(Perm.PROMOTIONS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> Any:
    return svc.schedule(session, actor, campaign_id, body.at if body else None)


@router.post("/campaigns/{campaign_id}:cancel", response_model=CampaignOut)
def cancel(
    campaign_id: uuid.UUID,
    actor: Actor = Depends(require(Perm.PROMOTIONS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> Any:
    return svc.cancel(session, actor, campaign_id)


@router.get("/campaigns/{campaign_id}/results")
def results(
    campaign_id: uuid.UUID,
    _: Actor = Depends(require(Perm.PROMOTIONS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> dict[str, Any]:
    return svc.results(session, campaign_id)


@router.post("/campaigns:draft-message")
def draft_message(
    body: DraftIn,
    actor: Actor = Depends(require(Perm.PROMOTIONS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> dict[str, Any]:
    """AI drafts the text; nothing is sent until the admin edits and schedules it (PRM-05)."""
    return ai.draft_promotion(session, actor, body.brief, get_store(session, actor.store_id).name)
