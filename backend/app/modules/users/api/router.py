from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Cookie, Depends, Request, Response
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import Field
from sqlalchemy.orm import Session

from app.modules.users.api.deps import bearer, current_actor, require
from app.modules.users.application import audit, services
from app.shared.api.http import client_ip
from app.shared.api.schemas import ApiModel, Page, clamp_limit, decode_cursor, encode_cursor
from app.shared.config.settings import get_settings
from app.shared.db.base import get_session
from app.shared.kernel.actor import Actor, Perm
from app.shared.kernel.errors import Unauthorized

router = APIRouter(tags=["auth & users"])
REFRESH_COOKIE = "retailos_refresh"


class LoginIn(ApiModel):
    username: str = Field(min_length=1, max_length=60)
    password: str = Field(min_length=1, max_length=200)


class PinLoginIn(ApiModel):
    username: str = Field(min_length=1, max_length=60)
    pin: str = Field(min_length=4, max_length=6)


class RefreshIn(ApiModel):
    refresh_token: str | None = None


class RoleOut(ApiModel):
    id: uuid.UUID
    name: str
    is_builtin: bool
    permission_codes: list[str] = Field(serialization_alias="permissions")
    limits: dict[str, Any]


class UserOut(ApiModel):
    id: uuid.UUID
    username: str
    full_name: str
    email: str | None
    role_id: uuid.UUID
    role_name: str
    store_id: uuid.UUID
    is_active: bool
    must_change_password: bool
    last_login_at: datetime | None


class MeOut(UserOut):
    permissions: list[str]
    max_discount_pct: Decimal
    can_see_cost: bool


class TokenOut(ApiModel):
    access_token: str
    refresh_token: str
    token_type: str = "Bearer"  # noqa: S105 - OAuth token type, not a secret
    expires_in: int
    must_change_password: bool
    user: UserOut


def _user_out(u: Any) -> UserOut:
    return UserOut(
        id=u.id,
        username=u.username,
        full_name=u.full_name,
        email=u.email,
        role_id=u.role_id,
        role_name=u.role.name,
        store_id=u.store_id,
        is_active=u.is_active,
        must_change_password=u.must_change_password,
        last_login_at=u.last_login_at,
    )


def _token_response(response: Response, pair: services.TokenPair) -> TokenOut:
    s = get_settings()
    response.set_cookie(
        REFRESH_COOKIE,
        pair.refresh_token,
        httponly=True,
        secure=s.is_production,
        samesite="strict",
        max_age=s.refresh_token_days * 86400,
        path="/api/v1/auth",
    )
    return TokenOut(
        access_token=pair.access_token,
        refresh_token=pair.refresh_token,
        expires_in=s.access_token_minutes * 60,
        must_change_password=pair.must_change_password,
        user=_user_out(pair.user),
    )


class AuthConfigOut(ApiModel):
    provider: str = Field(description="neon_auth: password sign-in through Neon Auth; local: RetailOS passwords")
    neon_auth_url: str | None = None


@router.get("/auth/config", response_model=AuthConfigOut)
def auth_config() -> AuthConfigOut:
    """Public: tells the web app how to sign in, so one build works in the cloud and in an offline shop."""
    s = get_settings()
    if services.identity() is None:
        return AuthConfigOut(provider="local")
    return AuthConfigOut(provider="neon_auth", neon_auth_url=s.neon_auth_base_url or None)


def _me_out(user: Any, actor: Actor) -> MeOut:
    return MeOut(
        **_user_out(user).model_dump(),
        permissions=sorted(actor.permissions),
        max_discount_pct=actor.max_discount_pct,
        can_see_cost=actor.can_see_cost,
    )


@router.post("/auth/session", response_model=MeOut)
def identity_session(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    session: Session = Depends(get_session, scope="function"),
) -> MeOut:
    """After a Neon Auth sign-in: verify the token, audit the login and return the signed-in user."""
    if credentials is None:
        raise Unauthorized("Sign in required", code="UNAUTHORIZED")
    claims = services.verify_identity_token(credentials.credentials)
    user = services.identity_sign_in(session, claims, client_ip(request))
    return _me_out(user, services.actor_for(user, client_ip(request)))


@router.post("/auth/password-changed", status_code=204)
def password_changed(
    actor: Actor = Depends(current_actor),
    session: Session = Depends(get_session, scope="function"),
) -> Response:
    """The web app changed the password with Neon Auth; clears the forced change on first sign-in (USR-04)."""
    services.password_changed(session, actor)
    return Response(status_code=204)


@router.post("/auth/login", response_model=TokenOut)
def login(
    body: LoginIn,
    request: Request,
    response: Response,
    session: Session = Depends(get_session, scope="function"),
) -> TokenOut:
    return _token_response(response, services.login(session, body.username, body.password, client_ip(request)))


@router.post("/auth/pin-login", response_model=TokenOut)
def pin_login(
    body: PinLoginIn,
    request: Request,
    response: Response,
    session: Session = Depends(get_session, scope="function"),
) -> TokenOut:
    return _token_response(response, services.pin_login(session, body.username, body.pin, client_ip(request)))


@router.post("/auth/refresh", response_model=TokenOut)
def refresh(
    response: Response,
    body: RefreshIn | None = None,
    retailos_refresh: str | None = Cookie(default=None),
    session: Session = Depends(get_session, scope="function"),
) -> TokenOut:
    token = (body.refresh_token if body else None) or retailos_refresh
    if not token:
        raise Unauthorized("No refresh token", code="SESSION_EXPIRED")
    return _token_response(response, services.refresh(session, token))


@router.post("/auth/logout", status_code=204)
def logout(
    response: Response,
    body: RefreshIn | None = None,
    retailos_refresh: str | None = Cookie(default=None),
    session: Session = Depends(get_session, scope="function"),
) -> Response:
    services.logout(session, (body.refresh_token if body else None) or retailos_refresh)
    response.delete_cookie(REFRESH_COOKIE, path="/api/v1/auth")
    response.status_code = 204
    return response


class ChangePasswordIn(ApiModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=200)


@router.post("/auth/change-password", status_code=204)
def change_password(
    body: ChangePasswordIn,
    actor: Actor = Depends(current_actor),
    session: Session = Depends(get_session, scope="function"),
) -> Response:
    services.change_password(session, actor, body.current_password, body.new_password)
    return Response(status_code=204)


@router.get("/me", response_model=MeOut)
def me(actor: Actor = Depends(current_actor), session: Session = Depends(get_session, scope="function")) -> MeOut:
    user = services._get_user(session, actor.user_id)
    services.touch_session_activity(session, actor.user_id)
    return _me_out(user, actor)


class UserCreate(ApiModel):
    username: str = Field(min_length=3, max_length=60)
    full_name: str = Field(min_length=1, max_length=120)
    email: str | None = Field(default=None, max_length=254, description="Sign-in email; required with Neon Auth")
    password: str = Field(min_length=8, max_length=200)
    pin: str | None = Field(default=None, min_length=4, max_length=6)
    role_id: uuid.UUID
    store_id: uuid.UUID | None = None


class UserPatch(ApiModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    email: str | None = Field(default=None, max_length=254)
    role_id: uuid.UUID | None = None
    store_id: uuid.UUID | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=200)
    pin: str | None = Field(default=None, min_length=4, max_length=6)


@router.get("/users", response_model=list[UserOut])
def list_users(
    _: Actor = Depends(require(Perm.USERS_MANAGE)), session: Session = Depends(get_session, scope="function")
) -> list[UserOut]:
    return [_user_out(u) for u in services.list_users(session)]


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(
    body: UserCreate,
    actor: Actor = Depends(require(Perm.USERS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> UserOut:
    return _user_out(services.create_user(session, actor, body.model_dump()))


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(
    user_id: uuid.UUID,
    body: UserPatch,
    actor: Actor = Depends(require(Perm.USERS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> UserOut:
    return _user_out(services.update_user(session, actor, user_id, body.model_dump(exclude_unset=True)))


class RoleIn(ApiModel):
    name: str = Field(min_length=2, max_length=60)
    permissions: list[str]
    limits: dict[str, Any] = Field(default_factory=dict)


class RolePatch(ApiModel):
    permissions: list[str] | None = None
    limits: dict[str, Any] | None = None


@router.get("/roles", response_model=list[RoleOut])
def list_roles(
    _: Actor = Depends(require(Perm.USERS_MANAGE)), session: Session = Depends(get_session, scope="function")
) -> list[RoleOut]:
    return [RoleOut.model_validate(r) for r in services.list_roles(session)]


@router.get("/permissions", response_model=list[str])
def list_permissions(_: Actor = Depends(require(Perm.USERS_MANAGE))) -> list[str]:
    return Perm.all()


@router.post("/roles", response_model=RoleOut, status_code=201)
def create_role(
    body: RoleIn,
    actor: Actor = Depends(require(Perm.USERS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> RoleOut:
    return RoleOut.model_validate(services.create_role(session, actor, body.name, body.permissions, body.limits))


@router.patch("/roles/{role_id}", response_model=RoleOut)
def update_role(
    role_id: uuid.UUID,
    body: RolePatch,
    actor: Actor = Depends(require(Perm.USERS_MANAGE)),
    session: Session = Depends(get_session, scope="function"),
) -> RoleOut:
    return RoleOut.model_validate(services.update_role(session, actor, role_id, body.permissions, body.limits))


class AuditOut(ApiModel):
    id: uuid.UUID
    user_id: uuid.UUID | None
    username: str | None
    action: str
    entity: str
    entity_id: str | None
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    ip: str | None
    at: datetime


@router.get("/audit-log", response_model=Page[AuditOut])
def audit_log(
    user_id: uuid.UUID | None = None,
    action: str | None = None,
    entity: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: int = 50,
    cursor: str | None = None,
    _: Actor = Depends(require(Perm.AUDIT_VIEW)),
    session: Session = Depends(get_session, scope="function"),
) -> Page[AuditOut]:
    limit = clamp_limit(limit)
    rows = audit.search(session, user_id, action, entity, date_from, date_to, decode_cursor(cursor), limit + 1)
    nxt = encode_cursor(rows[limit - 1].id) if len(rows) > limit else None
    return Page[AuditOut](items=[AuditOut.model_validate(r) for r in rows[:limit]], next_cursor=nxt)
