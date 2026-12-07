"""Small HTTP helpers shared by all routers: ETag/If-Match, client IP, rate limiting, idempotent replies."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable
from typing import Any

from fastapi import Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.shared.db.idempotency import Idempotency
from app.shared.kernel.actor import Actor
from app.shared.kernel.errors import PreconditionFailed, PreconditionRequired, RateLimited


def etag(version: int) -> str:
    return f'W/"{version}"'


def check_if_match(if_match: str | None, current_version: int) -> None:
    """Optimistic locking for edits of products, offers and settings."""
    if not if_match:
        raise PreconditionRequired("Send the If-Match header with the ETag you loaded", code="IF_MATCH_REQUIRED")
    if if_match.strip() not in (etag(current_version), f'"{current_version}"', str(current_version)):
        raise PreconditionFailed("This record was changed by someone else; reload it", code="VERSION_MISMATCH")


def set_etag(response: Response, version: int) -> None:
    response.headers["ETag"] = etag(version)


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


class RateLimiter:
    """In-process sliding window limiter for public endpoints (single server in v1)."""

    def __init__(self, limit: int, window_seconds: int) -> None:
        self.limit, self.window = limit, window_seconds
        self.hits: dict[str, deque[float]] = defaultdict(deque)
        self.lock = threading.Lock()

    def __call__(self, request: Request) -> None:
        key = f"{request.url.path}:{client_ip(request)}"
        now = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and now - q[0] > self.window:
                q.popleft()
            if len(q) >= self.limit:
                raise RateLimited("Too many requests, try again in a minute")
            q.append(now)

    def reset(self) -> None:
        with self.lock:
            self.hits.clear()


def idempotent(
    session: Session,
    actor: Actor,
    key: str | None,
    endpoint: str,
    payload: BaseModel | dict[str, Any] | None,
    action: Callable[[], Any],
    status_code: int = 200,
) -> JSONResponse:
    """Run `action` once per Idempotency-Key; replays return the stored response."""
    body = payload.model_dump_json() if isinstance(payload, BaseModel) else repr(sorted((payload or {}).items()))
    idem = Idempotency(session, actor.user_id, key, endpoint)
    previous = idem.previous(body)
    if previous is not None:
        return JSONResponse(
            previous.response, status_code=previous.status_code, headers={"Idempotent-Replayed": "true"}
        )
    result = action()
    data = jsonable_encoder(result.model_dump(mode="json", by_alias=True) if isinstance(result, BaseModel) else result)
    idem.save(body, status_code, data)
    return JSONResponse(data, status_code=status_code)
