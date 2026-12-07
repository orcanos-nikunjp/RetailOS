"""Domain errors with stable machine-readable codes, mapped to RFC 9457 Problem Details at the API edge."""

from __future__ import annotations

from typing import Any


class DomainError(Exception):
    status = 422
    code = "DOMAIN_RULE_VIOLATED"

    def __init__(self, message: str, code: str | None = None, **extra: Any) -> None:
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        self.extra = extra


class NotFound(DomainError):
    status = 404
    code = "NOT_FOUND"


class Conflict(DomainError):
    status = 409
    code = "CONFLICT"


class Forbidden(DomainError):
    status = 403
    code = "FORBIDDEN"


class Unauthorized(DomainError):
    status = 401
    code = "UNAUTHORIZED"


class PreconditionFailed(DomainError):
    status = 412
    code = "PRECONDITION_FAILED"


class PreconditionRequired(DomainError):
    status = 428
    code = "PRECONDITION_REQUIRED"


class RateLimited(DomainError):
    status = 429
    code = "RATE_LIMITED"


class ServiceUnavailable(DomainError):
    status = 503
    code = "SERVICE_UNAVAILABLE"


class BadRequest(DomainError):
    status = 400
    code = "BAD_REQUEST"
