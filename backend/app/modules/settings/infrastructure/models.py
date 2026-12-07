from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.db.base import Base, Entity

S = {"schema": "settings"}


class Store(Entity, Base):
    __tablename__ = "store"
    __table_args__ = S
    name: Mapped[str] = mapped_column(String(120))
    address: Mapped[str] = mapped_column(Text, default="")
    gstin: Mapped[str | None] = mapped_column(String(15))
    state_code: Mapped[str] = mapped_column(String(2), default="24")
    phone: Mapped[str] = mapped_column(String(20), default="")
    logo_key: Mapped[str | None] = mapped_column(String(200))
    invoice_prefix: Mapped[str] = mapped_column(String(20), default="INV")
    credit_note_prefix: Mapped[str] = mapped_column(String(20), default="CN")
    invoice_footer: Mapped[str] = mapped_column(Text, default="Thank you for shopping with us!")
    return_policy: Mapped[str] = mapped_column(Text, default="Exchange within 7 days with invoice.")
    fy_start_month: Mapped[int] = mapped_column(default=4)
    # receipt / label / a4 printer config: {"receipt": {"driver": "network", "host": "...", "port": 9100}, ...}
    printers: Mapped[dict[str, Any]] = mapped_column(default=dict)
    is_active: Mapped[bool] = mapped_column(default=True)


class BusinessProfile(Entity, Base):
    __tablename__ = "business_profile"
    __table_args__ = S
    business_type: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(120))
    is_active: Mapped[bool] = mapped_column(default=True)
    tax_regime: Mapped[dict[str, Any]] = mapped_column(default=dict)
    units: Mapped[list[Any]] = mapped_column(default=list)
    feature_flags: Mapped[dict[str, Any]] = mapped_column(default=dict)
    code_format: Mapped[dict[str, Any]] = mapped_column(default=dict)
    invoice_template: Mapped[dict[str, Any]] = mapped_column(default=dict)
    terminology: Mapped[dict[str, Any]] = mapped_column(default=dict)
    size_charts: Mapped[dict[str, Any]] = mapped_column(default=dict)
    enabled_modules: Mapped[list[Any]] = mapped_column(default=list)


class Integration(Entity, Base):
    """Credentials for WhatsApp and the AI provider. Secrets are Fernet-encrypted and never returned (SET-04)."""

    __tablename__ = "integration"
    __table_args__ = (UniqueConstraint("kind"), S)
    kind: Mapped[str] = mapped_column(String(30))
    enabled: Mapped[bool] = mapped_column(default=False)
    config: Mapped[dict[str, Any]] = mapped_column(default=dict)
    secret_encrypted: Mapped[str | None] = mapped_column(Text)


class Backup(Base):
    __tablename__ = "backup"
    __table_args__ = S
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    started_at: Mapped[datetime]
    finished_at: Mapped[datetime | None]
    status: Mapped[str] = mapped_column(String(20))  # RUNNING, OK, FAILED
    target: Mapped[str] = mapped_column(String(20), default="local")
    file_name: Mapped[str | None] = mapped_column(String(255))
    size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    verified: Mapped[bool] = mapped_column(default=False)
    error: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None]
