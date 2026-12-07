"""Runtime configuration from environment variables (12-factor). No secrets have defaults in production."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


def _database_url() -> str:
    """Hosted databases (Neon, Render) hand out `postgres://` / `postgresql://` URLs; use the psycopg 3 driver."""
    url = _env("RETAILOS_DATABASE_URL", "postgresql+psycopg://retailos:retailos@localhost:5432/retailos")
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url.removeprefix(prefix)
    return url


@dataclass(frozen=True)
class AppSettings:
    environment: str = field(default_factory=lambda: _env("RETAILOS_ENV", "development"))
    database_url: str = field(default_factory=_database_url)
    jwt_secret: str = field(default_factory=lambda: _env("RETAILOS_JWT_SECRET", "dev-only-change-me-0123456789abcdef"))
    # Fernet key (urlsafe base64, 32 bytes) used to encrypt integration secrets at rest (SET-04).
    secret_key: str = field(
        default_factory=lambda: _env("RETAILOS_SECRET_KEY", "ZGV2LW9ubHktY2hhbmdlLW1lLTAxMjM0NTY3ODlhYmM=")
    )
    data_dir: Path = field(default_factory=lambda: Path(_env("RETAILOS_DATA_DIR", "./data")))
    access_token_minutes: int = field(default_factory=lambda: int(_env("RETAILOS_ACCESS_MINUTES", "15")))
    refresh_token_days: int = field(default_factory=lambda: int(_env("RETAILOS_REFRESH_DAYS", "7")))
    idle_timeout_minutes: int = field(default_factory=lambda: int(_env("RETAILOS_IDLE_MINUTES", "15")))
    argon2_time_cost: int = field(default_factory=lambda: int(_env("RETAILOS_ARGON2_TIME", "3")))
    argon2_memory_kib: int = field(default_factory=lambda: int(_env("RETAILOS_ARGON2_MEMORY", "65536")))
    cors_origins: tuple[str, ...] = field(
        default_factory=lambda: tuple(o for o in _env("RETAILOS_CORS", "http://localhost:5173").split(",") if o)
    )
    public_base_url: str = field(
        default_factory=lambda: _env("RETAILOS_PUBLIC_URL", _env("RENDER_EXTERNAL_URL", "https://retailos.local"))
    )
    # Built web app to serve from the API (single-container hosting); empty when Caddy serves it.
    web_dir: str = field(default_factory=lambda: _env("RETAILOS_WEB_DIR", ""))
    whatsapp_app_secret: str = field(default_factory=lambda: _env("RETAILOS_WA_APP_SECRET", ""))
    whatsapp_verify_token: str = field(default_factory=lambda: _env("RETAILOS_WA_VERIFY_TOKEN", ""))
    pg_bin_dir: str = field(default_factory=lambda: _env("RETAILOS_PG_BIN", ""))
    timezone: str = field(default_factory=lambda: _env("RETAILOS_TIMEZONE", "Asia/Kolkata"))
    backup_dir: Path = field(default_factory=lambda: Path(_env("RETAILOS_BACKUP_DIR", "./data/backups")))

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


@lru_cache
def get_settings() -> AppSettings:
    settings = AppSettings()
    if settings.is_production and "dev-only" in settings.jwt_secret:
        raise RuntimeError("RETAILOS_JWT_SECRET must be set in production")
    return settings
