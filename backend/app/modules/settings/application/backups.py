"""Backups with pg_dump (custom format) and one-click restore with pg_restore (SET-05, NFR-05)."""

from __future__ import annotations

import os
import shutil
import subprocess  # nosec B404 - fixed binaries, no shell, arguments are not user input
import uuid
from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.settings.infrastructure.models import Backup
from app.modules.users.application import audit
from app.shared.config.settings import get_settings
from app.shared.kernel.actor import Actor
from app.shared.kernel.errors import DomainError, NotFound
from app.shared.kernel.ids import new_id, utcnow


def _binary(name: str) -> str:
    bin_dir = get_settings().pg_bin_dir
    candidates = [Path(bin_dir) / name, Path(bin_dir) / f"{name}.exe"] if bin_dir else []
    for c in candidates:
        if c.exists():
            return str(c)
    found = shutil.which(name)
    if not found:
        raise DomainError(f"{name} was not found; set RETAILOS_PG_BIN", code="BACKUP_TOOL_MISSING")
    return found


def _conn_args(database_url: str) -> tuple[list[str], dict[str, str]]:
    u = urlparse(database_url.replace("+psycopg", ""))
    args = [
        "-h",
        u.hostname or "localhost",
        "-p",
        str(u.port or 5432),
        "-U",
        unquote(u.username or "postgres"),
        "-d",
        u.path.lstrip("/"),
    ]
    env = {**os.environ, "PGPASSWORD": unquote(u.password or "")}
    # Hosted databases (Neon) require TLS: carry sslmode from the URL over to the libpq tools.
    sslmode = parse_qs(u.query).get("sslmode")
    if sslmode:
        env["PGSSLMODE"] = sslmode[0]
    return args, env


def _run(cmd: list[str], env: dict[str, str]) -> None:
    result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=1800, check=False)  # nosec B603
    if result.returncode != 0:
        raise DomainError(result.stderr.strip()[-500:] or "backup tool failed", code="BACKUP_FAILED")


def run_backup(session: Session, actor: Actor | None) -> Backup:
    s = get_settings()
    s.backup_dir.mkdir(parents=True, exist_ok=True)
    backup = Backup(
        id=new_id(),
        started_at=utcnow(),
        status="RUNNING",
        target="local",
        created_by=actor.user_id if actor else None,
    )
    file_name = f"retailos-{backup.started_at:%Y%m%d-%H%M%S}-{backup.id.hex[:6]}.dump"
    path = s.backup_dir / file_name
    session.add(backup)
    session.flush()
    args, env = _conn_args(s.database_url_direct)
    try:
        _run([_binary("pg_dump"), "-Fc", "-f", str(path), *args], env)
        _run([_binary("pg_restore"), "--list", str(path)], env)  # verify the archive is readable
        backup.status, backup.verified = "OK", True
        backup.file_name, backup.size_bytes = file_name, path.stat().st_size
    except DomainError as exc:
        backup.status, backup.error = "FAILED", exc.message
    backup.finished_at = utcnow()
    audit.record(session, actor, "backup", "backup", backup.id, after={"status": backup.status, "file": file_name})
    return backup


def restore(session: Session, actor: Actor, backup_id: uuid.UUID) -> None:
    """Replace the database contents with a backup. The caller's session must not hold locks."""
    backup = session.get(Backup, backup_id)
    if backup is None or backup.status != "OK" or not backup.file_name:
        raise NotFound("Backup not found or not usable", code="BACKUP_NOT_FOUND")
    s = get_settings()
    path = s.backup_dir / backup.file_name
    if not path.exists():
        raise NotFound("Backup file is missing on disk", code="BACKUP_FILE_MISSING")
    audit.record(session, actor, "restore_started", "backup", backup.id)
    session.commit()
    session.close()
    args, env = _conn_args(s.database_url_direct)
    _run(
        [
            _binary("pg_restore"),
            "--clean",
            "--if-exists",
            "--no-owner",
            "--single-transaction",
            *args,
            str(path),
        ],
        env,
    )


def list_backups(session: Session) -> list[Backup]:
    return list(session.scalars(select(Backup).order_by(Backup.started_at.desc()).limit(50)))


def latest_status(session: Session) -> dict[str, object]:
    last = session.scalar(select(Backup).order_by(Backup.started_at.desc()).limit(1))
    if last is None:
        return {"status": "NEVER", "lastBackupAt": None, "stale": True}
    stale = last.status != "OK" or utcnow() - last.started_at > timedelta(hours=26)
    return {"status": last.status, "lastBackupAt": last.started_at.isoformat(), "stale": stale}
