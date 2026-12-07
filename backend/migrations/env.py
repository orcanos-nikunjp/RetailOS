"""Alembic environment. The database URL comes from RETAILOS_DATABASE_URL (or -x url=...)."""

from __future__ import annotations

from alembic import context
from sqlalchemy import create_engine

from app.shared.config.settings import get_settings
from app.shared.db.base import SCHEMAS
from app.shared.db.models import metadata

config = context.config


def _url() -> str:
    return context.get_x_argument(as_dictionary=True).get("url") or get_settings().database_url_direct


def include_name(name: str | None, type_: str, _parent: object) -> bool:
    return name in SCHEMAS if type_ == "schema" else True


def run_offline() -> None:
    context.configure(
        url=_url(),
        target_metadata=metadata,
        literal_binds=True,
        include_schemas=True,
        include_name=include_name,
        version_table_schema="core",
    )
    with context.begin_transaction():
        context.run_migrations()


def run_online() -> None:
    engine = create_engine(_url())
    with engine.connect() as conn:
        conn.exec_driver_sql("CREATE SCHEMA IF NOT EXISTS core")
        conn.commit()
        context.configure(
            connection=conn,
            target_metadata=metadata,
            include_schemas=True,
            include_name=include_name,
            version_table_schema="core",
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_offline()
else:
    run_online()
