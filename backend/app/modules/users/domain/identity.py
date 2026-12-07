"""IdentityProvider port: where passwords live and who signs users in (ADR 0012, Neon Auth).

RetailOS keeps roles, permissions, stores, PINs and the audit log. The identity provider owns the password and the
sign-in session, and hands the browser a short-lived token that the API verifies on every request.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class IdentityError(Exception):
    """The identity provider refused or could not be reached. `code` is a stable RetailOS error code."""

    def __init__(self, message: str, code: str = "IDENTITY_UNAVAILABLE") -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class IdentityClaims:
    subject: str  # the provider's user id, stored as users.user.auth_user_id
    email: str | None


class IdentityProvider(Protocol):
    def create_account(self, email: str, password: str, name: str) -> str:
        """Create the sign-in account (or re-link an existing one with the same password). Returns its user id."""
        ...

    def verify(self, token: str) -> IdentityClaims:
        """Check a bearer token's signature, issuer, audience and expiry. Raises IdentityError if it is not valid."""
        ...
