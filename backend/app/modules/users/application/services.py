"""Use cases for authentication, users, roles and approvals (USR-01..05)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.users.application import audit
from app.modules.users.domain.rules import (
    RoleLimits,
    validate_password,
    validate_pin,
    validate_username,
)
from app.modules.users.infrastructure.models import Permission, RefreshSession, Role, RolePermission, User
from app.shared.auth import security
from app.shared.config.settings import get_settings
from app.shared.kernel.actor import EMPLOYEE_DEFAULT, Actor, Perm
from app.shared.kernel.errors import Conflict, DomainError, Forbidden, NotFound, Unauthorized
from app.shared.kernel.ids import utcnow

ROLE_ADMIN = "Admin"
ROLE_EMPLOYEE = "Employee"


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str
    must_change_password: bool
    user: User


def actor_for(user: User, ip: str | None = None) -> Actor:
    limits = RoleLimits.from_dict(user.role.limits or {})
    return Actor(
        user_id=user.id,
        username=user.username,
        store_id=user.store_id,
        role=user.role.name,
        permissions=frozenset(user.role.permission_codes),
        max_discount_pct=limits.max_discount_pct,
        can_see_cost=limits.can_see_cost,
        ip=ip,
    )


def ensure_builtin_roles(session: Session) -> tuple[Role, Role]:
    existing = {p.code for p in session.scalars(select(Permission))}
    for code in Perm.all():
        if code not in existing:
            session.add(Permission(code=code, description=code))
    session.flush()
    admin = session.scalar(select(Role).where(Role.name == ROLE_ADMIN))
    if admin is None:
        admin = Role(name=ROLE_ADMIN, is_builtin=True, limits=RoleLimits(Decimal("100"), True, True).to_dict())
        admin.permissions = [RolePermission(permission_code=c) for c in Perm.all()]
        session.add(admin)
    employee = session.scalar(select(Role).where(Role.name == ROLE_EMPLOYEE))
    if employee is None:
        employee = Role(name=ROLE_EMPLOYEE, is_builtin=True, limits=RoleLimits(Decimal("10"), False, False).to_dict())
        employee.permissions = [RolePermission(permission_code=c) for c in EMPLOYEE_DEFAULT]
        session.add(employee)
    session.flush()
    return admin, employee


# ---------- authentication ----------


def _issue(session: Session, user: User) -> TokenPair:
    s = get_settings()
    token, token_digest = security.new_refresh_token()
    session.add(
        RefreshSession(
            user_id=user.id,
            token_digest=token_digest,
            expires_at=utcnow() + timedelta(days=s.refresh_token_days),
        )
    )
    user.last_login_at = utcnow()
    return TokenPair(security.create_access_token(user.id, user.store_id), token, user.must_change_password, user)


def login(session: Session, username: str, password: str, ip: str | None) -> TokenPair:
    user = session.scalar(select(User).where(User.username == username.lower()))
    if user is None or not user.is_active or not security.verify_secret(user.password_hash, password):
        audit.record(session, None, "login_failed", "user", None, after={"username": username, "ip": ip})
        raise Unauthorized("Wrong username or password", code="INVALID_CREDENTIALS")
    audit.record(session, actor_for(user, ip), "login", "user", user.id)
    return _issue(session, user)


def pin_login(session: Session, username: str, pin: str, ip: str | None) -> TokenPair:
    user = session.scalar(select(User).where(User.username == username.lower()))
    if user is None or not user.is_active or not security.verify_secret(user.pin_hash, pin):
        audit.record(session, None, "pin_login_failed", "user", None, after={"username": username, "ip": ip})
        raise Unauthorized("Wrong user or PIN", code="INVALID_CREDENTIALS")
    if user.must_change_password:
        raise Forbidden("Sign in with your password first to set a new one", code="PASSWORD_CHANGE_REQUIRED")
    audit.record(session, actor_for(user, ip), "pin_login", "user", user.id)
    return _issue(session, user)


def refresh(session: Session, refresh_token: str) -> TokenPair:
    s = get_settings()
    rs = session.scalar(select(RefreshSession).where(RefreshSession.token_digest == security.digest(refresh_token)))
    now = utcnow()
    if rs is None or rs.revoked or rs.expires_at < now:
        raise Unauthorized("Session expired, please sign in again", code="SESSION_EXPIRED")
    if now - rs.last_used_at > timedelta(minutes=s.idle_timeout_minutes):
        rs.revoked = True
        raise Unauthorized("Signed out after inactivity", code="SESSION_IDLE_TIMEOUT")
    user = session.get(User, rs.user_id)
    if user is None or not user.is_active:
        raise Unauthorized("User is inactive", code="USER_INACTIVE")
    rs.revoked = True  # rotate: each refresh token is single use
    return _issue(session, user)


def logout(session: Session, refresh_token: str | None) -> None:
    if not refresh_token:
        return
    rs = session.scalar(select(RefreshSession).where(RefreshSession.token_digest == security.digest(refresh_token)))
    if rs:
        rs.revoked = True


def touch_session_activity(session: Session, user_id: uuid.UUID) -> None:
    """Keep refresh sessions alive while the user is active on the API."""
    for rs in session.scalars(
        select(RefreshSession).where(RefreshSession.user_id == user_id, RefreshSession.revoked.is_(False))
    ):
        rs.last_used_at = utcnow()


def change_password(session: Session, actor: Actor, current: str, new: str) -> None:
    user = _get_user(session, actor.user_id)
    if not security.verify_secret(user.password_hash, current):
        raise DomainError("Current password is wrong", code="INVALID_CREDENTIALS")
    validate_password(new)
    user.password_hash = security.hash_secret(new)
    user.must_change_password = False
    audit.record(session, actor, "password_changed", "user", user.id)


def load_actor(session: Session, user_id: uuid.UUID, ip: str | None) -> Actor:
    user = session.get(User, user_id)
    if user is None or not user.is_active:
        raise Unauthorized("User is inactive", code="USER_INACTIVE")
    return actor_for(user, ip)


def authorize(session: Session, actor: Actor, permission: str, approval_pin: str | None = None) -> Actor:
    """Allow when the actor holds the permission, or when a PIN of an active user who holds it is given.

    Returns the approving actor (the caller itself, or the approver).
    """
    if actor.has(permission):
        return actor
    if approval_pin:
        for user in session.scalars(select(User).where(User.is_active.is_(True), User.pin_hash.is_not(None))):
            if permission in user.role.permission_codes and security.verify_secret(user.pin_hash, approval_pin):
                approver = actor_for(user, actor.ip)
                audit.record(
                    session,
                    actor,
                    "approval_granted",
                    "permission",
                    permission,
                    after={"approved_by": user.username},
                )
                return approver
        raise Forbidden("Approval PIN is not valid for this action", code="APPROVAL_PIN_INVALID")
    raise Forbidden("This action needs an admin approval PIN", code="APPROVAL_REQUIRED", permission=permission)


def verify_own_pin(session: Session, actor: Actor, pin: str) -> None:
    """Re-authentication for dangerous actions (restore): the caller's own PIN must match."""
    user = session.get(User, actor.user_id)
    if user is None or not user.pin_hash or not security.verify_secret(user.pin_hash, pin):
        audit.record(session, actor, "pin_check_failed", "user", actor.user_id)
        raise Forbidden("PIN is not correct", code="APPROVAL_PIN_INVALID")


# ---------- user management ----------


def _get_user(session: Session, user_id: uuid.UUID) -> User:
    user = session.get(User, user_id)
    if user is None:
        raise NotFound("User not found", code="USER_NOT_FOUND")
    return user


def _get_role(session: Session, role_id: uuid.UUID) -> Role:
    role = session.get(Role, role_id)
    if role is None:
        raise NotFound("Role not found", code="ROLE_NOT_FOUND")
    return role


USER_FIELDS = ["username", "full_name", "role_id", "store_id", "is_active"]


def create_user(session: Session, actor: Actor, data: dict[str, Any]) -> User:
    validate_username(data["username"])
    validate_password(data["password"])
    if session.scalar(select(User).where(User.username == data["username"])):
        raise Conflict("Username already exists", code="USERNAME_TAKEN")
    _get_role(session, data["role_id"])
    user = User(
        username=data["username"],
        full_name=data["full_name"],
        password_hash=security.hash_secret(data["password"]),
        role_id=data["role_id"],
        store_id=data.get("store_id") or actor.store_id,
        must_change_password=True,
        created_by=actor.user_id,
    )
    if data.get("pin"):
        validate_pin(data["pin"])
        user.pin_hash = security.hash_secret(data["pin"])
    session.add(user)
    session.flush()
    session.refresh(user)
    audit.record(session, actor, "create", "user", user.id, after=audit.snapshot(user, USER_FIELDS))
    return user


def update_user(session: Session, actor: Actor, user_id: uuid.UUID, data: dict[str, Any]) -> User:
    user = _get_user(session, user_id)
    before = audit.snapshot(user, USER_FIELDS)
    if "full_name" in data:
        user.full_name = data["full_name"]
    if "role_id" in data:
        _get_role(session, data["role_id"])
        user.role_id = data["role_id"]
    if "store_id" in data:
        user.store_id = data["store_id"]
    if "is_active" in data:
        if user.id == actor.user_id and not data["is_active"]:
            raise DomainError("You can't deactivate yourself", code="SELF_DEACTIVATION")
        user.is_active = data["is_active"]
        if not user.is_active:
            for rs in session.scalars(select(RefreshSession).where(RefreshSession.user_id == user.id)):
                rs.revoked = True
    if data.get("password"):
        validate_password(data["password"])
        user.password_hash = security.hash_secret(data["password"])
        user.must_change_password = True
    if data.get("pin"):
        validate_pin(data["pin"])
        user.pin_hash = security.hash_secret(data["pin"])
    user.updated_by = actor.user_id
    session.flush()
    session.refresh(user)
    audit.record(session, actor, "update", "user", user.id, before=before, after=audit.snapshot(user, USER_FIELDS))
    return user


def list_users(session: Session) -> list[User]:
    return list(session.scalars(select(User).order_by(User.username)))


def list_roles(session: Session) -> list[Role]:
    return list(session.scalars(select(Role).order_by(Role.name)))


def create_role(session: Session, actor: Actor, name: str, permissions: list[str], limits: dict[str, Any]) -> Role:
    unknown = set(permissions) - set(Perm.all())
    if unknown:
        raise DomainError(f"Unknown permissions: {', '.join(sorted(unknown))}", code="UNKNOWN_PERMISSION")
    if session.scalar(select(Role).where(Role.name == name)):
        raise Conflict("A role with this name exists", code="ROLE_NAME_TAKEN")
    role = Role(name=name, limits=RoleLimits.from_dict(limits).to_dict(), created_by=actor.user_id)
    role.permissions = [RolePermission(permission_code=p) for p in sorted(set(permissions))]
    session.add(role)
    session.flush()
    audit.record(
        session,
        actor,
        "create",
        "role",
        role.id,
        after={"name": name, "permissions": sorted(permissions), "limits": role.limits},
    )
    return role


def update_role(
    session: Session,
    actor: Actor,
    role_id: uuid.UUID,
    permissions: list[str] | None,
    limits: dict[str, Any] | None,
) -> Role:
    role = _get_role(session, role_id)
    before = {"permissions": role.permission_codes, "limits": role.limits}
    if permissions is not None:
        if role.is_builtin and role.name == ROLE_ADMIN:
            raise DomainError("The Admin role always has every permission", code="BUILTIN_ROLE")
        unknown = set(permissions) - set(Perm.all())
        if unknown:
            raise DomainError(f"Unknown permissions: {', '.join(sorted(unknown))}", code="UNKNOWN_PERMISSION")
        role.permissions = [RolePermission(permission_code=p) for p in sorted(set(permissions))]
    if limits is not None:
        role.limits = RoleLimits.from_dict(limits).to_dict()
    session.flush()
    audit.record(
        session,
        actor,
        "update",
        "role",
        role.id,
        before=before,
        after={"permissions": role.permission_codes, "limits": role.limits},
    )
    return role
