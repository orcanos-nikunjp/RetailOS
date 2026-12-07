"""users: sign-in email and Neon Auth identity link; local password optional (ADR 0012)

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-07 12:00:00

Backward compatible: only adds nullable columns and relaxes a NOT NULL, so the previous release keeps working.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("user", sa.Column("email", sa.String(length=254), nullable=True), schema="users")
    op.add_column("user", sa.Column("auth_user_id", sa.String(length=64), nullable=True), schema="users")
    op.create_unique_constraint(op.f("uq_user_email"), "user", ["email"], schema="users")
    op.create_unique_constraint(op.f("uq_user_auth_user_id"), "user", ["auth_user_id"], schema="users")
    op.alter_column("user", "password_hash", existing_type=sa.String(length=255), nullable=True, schema="users")


def downgrade() -> None:
    op.alter_column("user", "password_hash", existing_type=sa.String(length=255), nullable=False, schema="users")
    op.drop_constraint(op.f("uq_user_auth_user_id"), "user", schema="users", type_="unique")
    op.drop_constraint(op.f("uq_user_email"), "user", schema="users", type_="unique")
    op.drop_column("user", "auth_user_id", schema="users")
    op.drop_column("user", "email", schema="users")
