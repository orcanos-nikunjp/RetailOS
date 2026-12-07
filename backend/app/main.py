"""FastAPI application: wires every module's router under /api/v1, errors, logging and health checks."""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import bootstrap
from app.modules.catalogue.api.router import router as catalogue_router
from app.modules.counting.api.router import router as counting_router
from app.modules.customers.api.router import public_router as customers_public
from app.modules.customers.api.router import router as customers_router
from app.modules.feedback.api.router import public_router as feedback_public
from app.modules.feedback.api.router import router as feedback_router
from app.modules.inventory.api.router import router as inventory_router
from app.modules.messaging.api.router import public_router as messaging_public
from app.modules.messaging.api.router import router as messaging_router
from app.modules.offers.api.router import router as offers_router
from app.modules.pos.api.router import router as pos_router
from app.modules.promotions.api.router import router as promotions_router
from app.modules.reports.api.router import router as reports_router
from app.modules.settings.api.router import router as settings_router
from app.modules.users.api.router import router as users_router
from app.shared.api import problems
from app.shared.api.http import RateLimiter
from app.shared.api.schemas import ApiModel
from app.shared.config.settings import get_settings
from app.shared.db import models as _models  # noqa: F401  (registers all tables)
from app.shared.db.base import get_session
from app.shared.kernel.errors import NotFound

VERSION = "1.0.0"
log = logging.getLogger("retailos")


class JsonFormatter(logging.Formatter):
    """Structured logs; personal data is never logged (only ids)."""

    def format(self, record: logging.LogRecord) -> str:
        data: dict[str, Any] = {
            "ts": self.formatTime(record),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key in ("trace_id", "method", "path", "status", "ms", "user_id"):
            if hasattr(record, key):
                data[key] = getattr(record, key)
        if record.exc_info:
            data["exc"] = self.formatException(record.exc_info)
        return json.dumps(data, default=str)


def configure_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.INFO)


class StoreIn(ApiModel):
    name: str = Field(min_length=1, max_length=120)
    address: str = Field(default="", max_length=500)
    gstin: str | None = Field(default=None, min_length=15, max_length=15)
    state_code: str = Field(default="24", pattern=r"^\d{2}$")
    phone: str = Field(default="", max_length=20)


class SetupIn(ApiModel):
    store: StoreIn
    admin_username: str
    admin_full_name: str = Field(min_length=1, max_length=120)
    admin_email: str | None = Field(default=None, max_length=254, description="Owner's sign-in; needed with Neon Auth")
    admin_password: str
    admin_pin: str
    template: Literal["clothing", "grocery", "watches", "icecream"] = "clothing"


system = APIRouter(tags=["system"])
setup_limiter = RateLimiter(5, 60)


@system.get("/health")
def health(session: Session = Depends(get_session, scope="function")) -> dict[str, str]:
    session.execute(text("SELECT 1"))
    return {"status": "ok"}


@system.get("/version")
def version() -> dict[str, str]:
    return {"version": VERSION, "api": "v1"}


@system.get("/setup")
def setup_state(session: Session = Depends(get_session, scope="function")) -> dict[str, bool]:
    return {"setUp": bootstrap.is_set_up(session)}


@system.post("/setup", status_code=201, dependencies=[Depends(setup_limiter)])
def setup(body: SetupIn, session: Session = Depends(get_session, scope="function")) -> dict[str, str]:
    data = body.model_dump()
    admin = bootstrap.setup(session, data)
    return {"status": "READY", "adminUsername": admin.username}


def _has_nul(request: Request) -> bool:
    if "\x00" in request.url.path:
        return True
    return any("\x00" in k or "\x00" in v for k, v in request.query_params.multi_items())


def serve_web(app: FastAPI, root: Path) -> None:
    """Serve the built web app (single-container hosting). Unknown paths get index.html (client-side routes)."""
    root = root.resolve()
    index = root / "index.html"
    if not index.is_file():
        raise RuntimeError(f"RETAILOS_WEB_DIR has no index.html: {root}")

    @app.get("/{path:path}", include_in_schema=False)
    def web(path: str) -> FileResponse:
        if path == "api" or path.startswith("api/"):
            raise NotFound("No such API endpoint", code="NOT_FOUND")
        file = (root / path).resolve()
        if path and file.is_file() and file.is_relative_to(root):
            immutable = path.startswith("assets/")  # Vite fingerprints these file names
            cache = "public, max-age=31536000, immutable" if immutable else "no-cache"
            return FileResponse(file, headers={"Cache-Control": cache})
        return FileResponse(index, headers={"Cache-Control": "no-cache"})


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging()
    app = FastAPI(
        title="RetailOS API",
        version=VERSION,
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/docs" if not settings.is_production else None,
        redoc_url=None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["ETag", "Idempotent-Replayed", "X-Trace-Id"],
    )

    @app.middleware("http")
    async def trace(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        trace_id = request.headers.get("X-Trace-Id") or uuid.uuid4().hex
        request.state.trace_id = trace_id
        start = time.perf_counter()
        if _has_nul(request):  # PostgreSQL text can't hold NUL: reject it as invalid input, not a 500
            response: Response = problems.problem(
                422,
                "VALIDATION_FAILED",
                "Some fields are invalid",
                request,
                errors=[{"field": "query", "message": "NUL characters are not allowed"}],
            )
        else:
            response = await call_next(request)
        response.headers["X-Trace-Id"] = trace_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        actor = getattr(request.state, "actor", None)
        log.info(
            "request",
            extra={
                "trace_id": trace_id,
                "method": request.method,
                "path": request.url.path,
                "status": response.status_code,
                "ms": round((time.perf_counter() - start) * 1000),
                "user_id": str(actor.user_id) if actor else None,
            },
        )
        return response

    problems.install(app)
    problems.document(app)
    api = APIRouter(prefix="/api/v1")
    for r in (
        system,
        users_router,
        settings_router,
        catalogue_router,
        inventory_router,
        pos_router,
        customers_router,
        counting_router,
        offers_router,
        feedback_router,
        promotions_router,
        messaging_router,
        reports_router,
        customers_public,
        feedback_public,
        messaging_public,
    ):
        api.include_router(r)
    app.include_router(api)
    if settings.web_dir:
        serve_web(app, Path(settings.web_dir))  # after the API, so API routes win
    return app


app = create_app()
