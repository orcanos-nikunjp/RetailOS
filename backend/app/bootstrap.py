"""First-run setup: create the shop, the built-in roles, the first admin and the business profile (SET-01/02).

This is the composition root for setup, so it may call several modules' application services.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.settings.application import services as settings
from app.modules.users.application import audit
from app.modules.users.application import services as users
from app.modules.users.domain.rules import validate_password, validate_pin, validate_username
from app.modules.users.infrastructure.models import User
from app.shared.auth import security
from app.shared.kernel.errors import Conflict, DomainError
from app.shared.kernel.ids import new_id


def is_set_up(session: Session) -> bool:
    return bool(session.scalar(select(func.count()).select_from(User)))


def setup(session: Session, data: dict[str, Any]) -> User:
    """Runs once. Afterwards the endpoint refuses, so nobody can create a second 'first admin'."""
    if is_set_up(session):
        raise Conflict("RetailOS is already set up", code="ALREADY_SET_UP")
    validate_username(data["admin_username"])
    validate_password(data["admin_password"])
    validate_pin(data["admin_pin"])
    email = users.normalise_email(data.get("admin_email"))
    if users.identity() is not None and not email:
        raise DomainError("Enter the owner's email: it is their sign-in", code="EMAIL_REQUIRED")
    store = settings.create_store(session, {"id": new_id(), **data["store"]})
    admin_role, _ = users.ensure_builtin_roles(session)
    # With Neon Auth the password goes to the sign-in service; RetailOS keeps only the link (ADR 0012).
    auth_user_id = (
        users.create_sign_in_account(email, data["admin_password"], data["admin_full_name"]) if email else None
    )
    admin = User(
        username=data["admin_username"],
        full_name=data["admin_full_name"],
        email=email,
        auth_user_id=auth_user_id,
        password_hash=None if auth_user_id else security.hash_secret(data["admin_password"]),
        pin_hash=security.hash_secret(data["admin_pin"]),
        role_id=admin_role.id,
        store_id=store.id,
        must_change_password=False,
    )
    session.add(admin)
    session.flush()
    session.refresh(admin)
    actor = users.actor_for(admin)
    audit.record(session, actor, "setup", "store", store.id, after={"name": store.name})
    profile = data.get("profile") or settings.load_template(data.get("template") or "clothing")
    settings.apply_profile(session, actor, profile)
    return admin
