from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.shared.db.base import Base, Entity
from app.shared.kernel.ids import new_id, utcnow

S = {"schema": "users"}


class Permission(Base):
    __tablename__ = "permission"
    __table_args__ = S
    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    description: Mapped[str] = mapped_column(String(200), default="")


class Role(Entity, Base):
    __tablename__ = "role"
    __table_args__ = S
    name: Mapped[str] = mapped_column(String(60), unique=True)
    is_builtin: Mapped[bool] = mapped_column(default=False)
    # max_discount_pct, can_cancel_bills, can_see_cost
    limits: Mapped[dict[str, Any]] = mapped_column(default=dict)
    permissions: Mapped[list[RolePermission]] = relationship(cascade="all, delete-orphan", lazy="selectin")

    @property
    def permission_codes(self) -> list[str]:
        return sorted(p.permission_code for p in self.permissions)


class RolePermission(Base):
    __tablename__ = "role_permission"
    __table_args__ = S
    role_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.role.id"), primary_key=True)
    permission_code: Mapped[str] = mapped_column(ForeignKey("users.permission.code"), primary_key=True)


class User(Entity, Base):
    __tablename__ = "user"
    __table_args__ = S
    username: Mapped[str] = mapped_column(String(60), unique=True)
    full_name: Mapped[str] = mapped_column(String(120))
    # Sign-in email. With Neon Auth it is the account's login; without it, optional contact data.
    email: Mapped[str | None] = mapped_column(String(254), unique=True, default=None)
    # Neon Auth user id (token `sub`). Set when RetailOS creates the sign-in account (ADR 0012).
    auth_user_id: Mapped[str | None] = mapped_column(String(64), unique=True, default=None)
    # Local password (offline shop installs only). Empty when Neon Auth holds the password.
    password_hash: Mapped[str | None] = mapped_column(String(255), default=None)
    pin_hash: Mapped[str | None] = mapped_column(String(255), default=None)
    role_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.role.id"))
    store_id: Mapped[uuid.UUID] = mapped_column(index=True)
    is_active: Mapped[bool] = mapped_column(default=True)
    must_change_password: Mapped[bool] = mapped_column(default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(default=None)
    role: Mapped[Role] = relationship(lazy="joined")


class RefreshSession(Base):
    __tablename__ = "refresh_session"
    __table_args__ = S
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.user.id"), index=True)
    token_digest: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    last_used_at: Mapped[datetime] = mapped_column(default=utcnow)
    expires_at: Mapped[datetime]
    revoked: Mapped[bool] = mapped_column(default=False)


class AuditLog(Base):
    """Append-only. No update or delete path exists in the code (NFR-08)."""

    __tablename__ = "audit_log"
    __table_args__ = (
        Index("ix_audit_log_at", "at"),
        Index("ix_audit_log_entity", "entity", "entity_id"),
        S,
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    user_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    username: Mapped[str | None] = mapped_column(String(60))
    action: Mapped[str] = mapped_column(String(60))
    entity: Mapped[str] = mapped_column(String(60))
    entity_id: Mapped[str | None] = mapped_column(String(64))
    before: Mapped[dict[str, Any] | None] = mapped_column(default=None)
    after: Mapped[dict[str, Any] | None] = mapped_column(default=None)
    ip: Mapped[str | None] = mapped_column(String(64))
    store_id: Mapped[uuid.UUID | None] = mapped_column()
    at: Mapped[datetime] = mapped_column(default=utcnow)
