"""Authentication and permission dependencies used by every router. Checks happen on the server (USR rules)."""

from __future__ import annotations

import uuid
from collections.abc import Callable

from fastapi import Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.modules.users.application import services
from app.shared.api.http import client_ip
from app.shared.auth.security import decode_token, is_local_token
from app.shared.db.base import get_session
from app.shared.kernel.actor import Actor
from app.shared.kernel.errors import Forbidden, Unauthorized

bearer = HTTPBearer(auto_error=False)


def current_actor(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    session: Session = Depends(get_session, scope="function"),
) -> Actor:
    if credentials is None:
        raise Unauthorized("Sign in required", code="UNAUTHORIZED")
    token = credentials.credentials
    if is_local_token(token):
        # Issued by RetailOS: PIN switch on the counter, or every sign-in on an offline install.
        payload = decode_token(token, "access")
        actor = services.load_actor(session, uuid.UUID(payload["sub"]), client_ip(request))
    else:
        # Password sign-in through Neon Auth: verify the JWT against its JWKS, then map `sub` to the user.
        claims = services.verify_identity_token(token)
        actor = services.load_actor_for_identity(session, claims, client_ip(request))
    request.state.actor = actor
    return actor


def require(*permissions: str) -> Callable[..., Actor]:
    """Dependency factory: the caller must hold every listed permission."""

    def _dep(actor: Actor = Depends(current_actor)) -> Actor:
        missing = [p for p in permissions if not actor.has(p)]
        if missing:
            raise Forbidden("You don't have permission for this action", code="FORBIDDEN", missing=missing)
        return actor

    return _dep


def approval_pin(x_approval_pin: str | None = Header(default=None)) -> str | None:
    return x_approval_pin
