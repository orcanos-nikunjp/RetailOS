"""Neon Auth (Managed Better Auth) adapter for the IdentityProvider port.

- Tokens: EdDSA (Ed25519) JWTs from `authClient.token()`, verified against NEON_AUTH_JWKS_URL. Issuer and audience
  are the Neon Auth origin; tokens expire after 15 minutes.
- Accounts: created server-side with Better Auth's `POST /sign-up/email`, so an admin still sets a staff member's
  first password (USR-01, USR-04). The request carries an Origin that Neon Auth trusts (localhost by default).
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import httpx
import jwt

from app.modules.users.domain.identity import IdentityClaims, IdentityError

TIMEOUT_S = 15.0


class NeonAuthIdentity:
    def __init__(self, base_url: str, jwks_url: str, origin: str) -> None:
        self.base_url = base_url.rstrip("/")
        parsed = urlparse(self.base_url)
        self.issuer = f"{parsed.scheme}://{parsed.netloc}"
        self.origin = origin
        self._jwks = jwt.PyJWKClient(jwks_url or f"{self.base_url}/.well-known/jwks.json", lifespan=3600)

    def verify(self, token: str) -> IdentityClaims:
        try:
            key = self._jwks.get_signing_key_from_jwt(token)
            claims: dict[str, Any] = jwt.decode(
                token,
                key,
                algorithms=["EdDSA"],
                issuer=self.issuer,
                audience=self.issuer,
                options={"require": ["exp", "iat", "sub", "iss", "aud"]},
            )
        except jwt.PyJWKClientConnectionError as exc:
            raise IdentityError("Sign-in service can't be reached", code="IDENTITY_UNAVAILABLE") from exc
        except jwt.PyJWTError as exc:
            raise IdentityError("Invalid or expired token", code="TOKEN_INVALID") from exc
        if claims.get("banned"):
            raise IdentityError("This account is blocked", code="USER_INACTIVE")
        return IdentityClaims(subject=str(claims["sub"]), email=claims.get("email"))

    def _post(self, path: str, body: dict[str, Any]) -> httpx.Response:
        try:
            return httpx.post(
                f"{self.base_url}{path}",
                json=body,
                headers={"Origin": self.origin, "Accept": "application/json"},
                timeout=TIMEOUT_S,
            )
        except httpx.HTTPError as exc:
            raise IdentityError("Sign-in service can't be reached", code="IDENTITY_UNAVAILABLE") from exc

    def create_account(self, email: str, password: str, name: str) -> str:
        res = self._post("/sign-up/email", {"email": email, "password": password, "name": name})
        if res.is_success:
            return str(res.json()["user"]["id"])
        code = _error_code(res)
        if code in {"USER_ALREADY_EXISTS", "USER_ALREADY_EXISTS_USE_ANOTHER_EMAIL"}:
            # The account exists (e.g. a re-seeded database): link it only if the caller knows its password.
            signin = self._post("/sign-in/email", {"email": email, "password": password})
            if signin.is_success:
                return str(signin.json()["user"]["id"])
            raise IdentityError("A sign-in account with this email already exists", code="EMAIL_TAKEN")
        if code in {"PASSWORD_TOO_SHORT", "PASSWORD_TOO_LONG"}:
            raise IdentityError("Password length is not accepted by the sign-in service", code="WEAK_PASSWORD")
        if code in {"INVALID_EMAIL"}:
            raise IdentityError("Enter a valid email address", code="INVALID_EMAIL")
        if code in {"INVALID_ORIGIN"} or res.status_code == 403:
            raise IdentityError(
                "The sign-in service doesn't trust this server's origin; add it with `neon neon-auth domain add`",
                code="IDENTITY_MISCONFIGURED",
            )
        raise IdentityError(f"Sign-in service error ({res.status_code})", code="IDENTITY_UNAVAILABLE")


def _error_code(res: httpx.Response) -> str:
    try:
        return str(res.json().get("code") or "")
    except ValueError:
        return ""
