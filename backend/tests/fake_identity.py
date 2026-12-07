"""In-memory stand-in for Neon Auth: real Ed25519 JWTs signed with a test key, so token checks run for real."""

from __future__ import annotations

import uuid
from datetime import timedelta

import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.modules.users.domain.identity import IdentityClaims, IdentityError
from app.shared.kernel.ids import utcnow

ISSUER = "https://auth.neon.test"


class FakeIdentity:
    def __init__(self) -> None:
        self._key = Ed25519PrivateKey.generate()
        self.accounts: dict[str, tuple[str, str]] = {}  # email -> (user id, password)

    def create_account(self, email: str, password: str, name: str) -> str:
        if email in self.accounts:
            uid, known = self.accounts[email]
            if known == password:
                return uid
            raise IdentityError("A sign-in account with this email already exists", code="EMAIL_TAKEN")
        uid = str(uuid.uuid4())
        self.accounts[email] = (uid, password)
        return uid

    def sign_in(self, email: str, password: str) -> str:
        """What the browser gets from `authClient.token()` after `signIn.email`."""
        uid, known = self.accounts[email]
        assert known == password, "wrong password"
        return self.token(uid, email)

    def token(self, sub: str, email: str | None = None, minutes: int = 15, key: Ed25519PrivateKey | None = None) -> str:
        now = utcnow()
        claims = {"sub": sub, "email": email, "iss": ISSUER, "aud": ISSUER, "iat": now}
        claims["exp"] = now + timedelta(minutes=minutes)
        return jwt.encode(claims, key or self._key, algorithm="EdDSA")

    def verify(self, token: str) -> IdentityClaims:
        try:
            c = jwt.decode(token, self._key.public_key(), algorithms=["EdDSA"], issuer=ISSUER, audience=ISSUER)
        except jwt.PyJWTError as exc:
            raise IdentityError("Invalid or expired token", code="TOKEN_INVALID") from exc
        return IdentityClaims(subject=c["sub"], email=c.get("email"))
