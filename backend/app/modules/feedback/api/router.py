from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy.orm import Session

from app.modules.ai.application import services as ai
from app.modules.feedback.application import services as svc
from app.modules.users.api.deps import require
from app.shared.api.http import RateLimiter
from app.shared.api.schemas import ApiModel, Page, clamp_limit, decode_cursor, encode_cursor
from app.shared.db.base import get_session
from app.shared.kernel.actor import Actor, Perm

router = APIRouter(tags=["feedback"])
public_router = APIRouter(tags=["public"])
feedback_limiter = RateLimiter(20, 60)


class FeedbackIn(ApiModel):
    ratings: dict[str, int]
    comment: str | None = Field(default=None, max_length=2000)


class FeedbackOut(ApiModel):
    id: uuid.UUID
    invoice_id: uuid.UUID | None
    customer_id: uuid.UUID | None
    ratings: dict[str, Any]
    comment: str | None
    low_rating: bool
    status: str
    reply: str | None
    replied_by: str | None
    replied_at: datetime | None
    created_at: datetime


class ReplyIn(ApiModel):
    text: str = Field(default="", max_length=1000)
    resolve: bool = False


@public_router.post("/public/feedback/{token}", status_code=201, dependencies=[Depends(feedback_limiter)])
def submit(token: str, body: FeedbackIn, session: Session = Depends(get_session, scope="function")) -> dict[str, str]:
    """No login: the signed token from the bill QR identifies the invoice (FDB-01/02)."""
    svc.submit_public(session, token, body.ratings, body.comment)
    return {"status": "THANK_YOU"}


@router.get("/feedback", response_model=Page[FeedbackOut])
def list_feedback(
    low_only: bool = False,
    status: Literal["NEW", "RESOLVED"] | None = None,
    limit: int = 50,
    cursor: str | None = None,
    _: Actor = Depends(require(Perm.FEEDBACK_VIEW)),
    session: Session = Depends(get_session, scope="function"),
) -> Page[FeedbackOut]:
    limit = clamp_limit(limit)
    rows = svc.list_feedback(session, low_only, status, decode_cursor(cursor), limit + 1)
    return Page[FeedbackOut](
        items=[FeedbackOut.model_validate(r) for r in rows[:limit]],
        next_cursor=encode_cursor(rows[limit - 1].id) if len(rows) > limit else None,
    )


@router.post("/feedback/{feedback_id}:reply", response_model=FeedbackOut)
def reply(
    feedback_id: uuid.UUID,
    body: ReplyIn,
    actor: Actor = Depends(require(Perm.FEEDBACK_REPLY)),
    session: Session = Depends(get_session, scope="function"),
) -> Any:
    return svc.reply(session, actor, feedback_id, body.text, body.resolve)


@router.get("/feedback-summary")
def summary(
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    _: Actor = Depends(require(Perm.FEEDBACK_VIEW)),
    session: Session = Depends(get_session, scope="function"),
) -> dict[str, Any]:
    data = svc.summary(session, date_from, date_to)
    data.pop("comments", None)
    return data


@router.post("/feedback-summary:themes")
def themes(
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    actor: Actor = Depends(require(Perm.FEEDBACK_VIEW)),
    session: Session = Depends(get_session, scope="function"),
) -> dict[str, Any]:
    """AI groups comments into themes (FDB-05). Only comment text is sent, never names or numbers."""
    return ai.feedback_themes(session, actor, svc.summary(session, date_from, date_to)["comments"])
