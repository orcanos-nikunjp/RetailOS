"""Password/PIN hashing (Argon2id), JWT access tokens, signed public tokens and secret encryption."""

from __future__ import annotations

import base64
import hashlib
import secrets
import uuid
from datetime import timedelta
from functools import lru_cache
from typing import Any

import jwt
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.fernet import Fernet, InvalidToken

from app.shared.config.settings import get_settings
from app.shared.kernel.errors import Unauthorized
from app.shared.kernel.ids import utcnow

ALGORITHM = "HS256"


@lru_cache
def _hasher() -> PasswordHasher:
    s = get_settings()
    return PasswordHasher(time_cost=s.argon2_time_cost, memory_cost=s.argon2_memory_kib, type=Type.ID)


def hash_secret(plain: str) -> str:
    return _hasher().hash(plain)


def verify_secret(hashed: str | None, plain: str) -> bool:
    if not hashed:
        return False
    try:
        return _hasher().verify(hashed, plain)
    except VerificationError, InvalidHashError:
        return False


def create_access_token(user_id: uuid.UUID, store_id: uuid.UUID) -> str:
    s = get_settings()
    now = utcnow()
    payload = {
        "sub": str(user_id),
        "store": str(store_id),
        "typ": "access",
        "iat": now,
        "exp": now + timedelta(minutes=s.access_token_minutes),
    }
    return jwt.encode(payload, s.jwt_secret, algorithm=ALGORITHM)


def decode_token(token: str, expected_type: str) -> dict[str, Any]:
    try:
        payload: dict[str, Any] = jwt.decode(token, get_settings().jwt_secret, algorithms=[ALGORITHM])
    except jwt.PyJWTError as exc:
        raise Unauthorized("Invalid or expired token", code="TOKEN_INVALID") from exc
    if payload.get("typ") != expected_type:
        raise Unauthorized("Wrong token type", code="TOKEN_INVALID")
    return payload


def is_local_token(token: str) -> bool:
    """RetailOS's own tokens (PIN switch, offline installs) are HS256; Neon Auth tokens are EdDSA."""
    try:
        return jwt.get_unverified_header(token).get("alg") == ALGORITHM
    except jwt.PyJWTError:
        return False


def create_signed_token(purpose: str, subject: str, days: int = 30) -> str:
    """Signed token for public links (feedback QR, registration). Purpose-bound so tokens can't be reused."""
    now = utcnow()
    payload = {"sub": subject, "typ": purpose, "iat": now, "exp": now + timedelta(days=days)}
    return jwt.encode(payload, get_settings().jwt_secret, algorithm=ALGORITHM)


def new_refresh_token() -> tuple[str, str]:
    """Returns (token for the client, sha256 digest to store)."""
    token = secrets.token_urlsafe(48)
    return token, digest(token)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


@lru_cache
def _fernet() -> Fernet:
    raw = get_settings().secret_key
    try:
        return Fernet(raw.encode())
    except ValueError:
        # Not a Fernet key (e.g. a host-generated random secret): derive one. Same secret -> same key.
        if len(raw) < 32:
            raise RuntimeError(
                "RETAILOS_SECRET_KEY must be a Fernet key or a random secret of 32+ characters"
            ) from None
        return Fernet(base64.urlsafe_b64encode(hashlib.sha256(raw.encode()).digest()))


def encrypt(plain: str) -> str:
    return _fernet().encrypt(plain.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as exc:
        raise ValueError("Secret could not be decrypted; was the secret key changed?") from exc
