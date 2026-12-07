from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.db.base import Base, Entity
from app.shared.kernel.ids import new_id, utcnow

S = {"schema": "promotions"}


class Campaign(Entity, Base):
    __tablename__ = "campaign"
    __table_args__ = S
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(20), default="MANUAL")  # MANUAL, BIRTHDAY, ANNIVERSARY, WINBACK
    audience_segment_id: Mapped[uuid.UUID | None]
    template: Mapped[str] = mapped_column(String(80))
    message_text: Mapped[str] = mapped_column(Text, default="")
    media_key: Mapped[str | None] = mapped_column(String(200))
    offer_id: Mapped[uuid.UUID | None]
    winback_days: Mapped[int | None]
    scheduled_at: Mapped[datetime | None]
    status: Mapped[str] = mapped_column(String(12), default="DRAFT")  # DRAFT, SCHEDULED, ACTIVE, DONE, CANCELLED
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]


class CampaignRecipient(Base):
    __tablename__ = "campaign_recipient"
    __table_args__ = (UniqueConstraint("campaign_id", "customer_id", "period"), S)
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    campaign_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("promotions.campaign.id"), index=True)
    customer_id: Mapped[uuid.UUID]
    period: Mapped[str] = mapped_column(String(10), default="once")  # e.g. 2026 for yearly birthday wishes
    message_id: Mapped[uuid.UUID | None]
    coupon_code: Mapped[str | None] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(12), default="QUEUED")
    sent_at: Mapped[datetime] = mapped_column(default=utcnow)
