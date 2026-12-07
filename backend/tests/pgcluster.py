"""Throwaway PostgreSQL clusters from the portable binaries, for tests and end-to-end runs (no Docker needed)."""

from __future__ import annotations

import atexit
import os
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path


def _pg_bin() -> Path:
    env = os.environ.get("RETAILOS_PG_BIN")
    candidates = [Path(env)] if env else []
    candidates.append(Path(__file__).resolve().parents[3] / "tools" / "pgsql" / "bin")
    for c in candidates:
        if (c / "initdb").exists() or (c / "initdb.exe").exists():
            return c
    found = shutil.which("initdb")
    if found:
        return Path(found).parent
    raise RuntimeError("PostgreSQL binaries not found: set TEST_DATABASE_URL or RETAILOS_PG_BIN")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _cleanup_stale_clusters(bin_dir: Path, current: Path) -> None:
    """Stop and delete throwaway clusters left behind by test runs that were killed before atexit ran."""
    prefix = current.name[: current.name.rfind("-") + 1]  # "retailos-test-" or "retailos-e2e-"
    for old in Path(tempfile.gettempdir()).glob(f"{prefix}*"):
        if old == current:
            continue
        if (old / "pgdata" / "postmaster.pid").exists():
            subprocess.run(
                [str(bin_dir / "pg_ctl"), "-D", str(old / "pgdata"), "-m", "immediate", "stop"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        shutil.rmtree(old, ignore_errors=True)


def start_cluster(tmp: Path, db_name: str) -> str:
    """Start a throwaway PostgreSQL cluster in `tmp`, create `db_name`, and stop it when the process exits."""
    bin_dir = _pg_bin()
    _cleanup_stale_clusters(bin_dir, tmp)
    data = tmp / "pgdata"
    port = _free_port()
    subprocess.run(
        [
            str(bin_dir / "initdb"),
            "-D",
            str(data),
            "-U",
            "retailos",
            "-A",
            "trust",
            "-E",
            "UTF8",
            "--locale=C",
        ],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            str(bin_dir / "pg_ctl"),
            "-D",
            str(data),
            "-o",
            f"-p {port} -F",
            "-l",
            str(tmp / "pg.log"),
            "-w",
            "start",
        ],
        check=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )  # the server inherits pipes on Windows: never capture them
    atexit.register(
        lambda: subprocess.run(
            [str(bin_dir / "pg_ctl"), "-D", str(data), "-m", "immediate", "stop"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    )
    for _ in range(50):
        if (
            subprocess.run(
                [
                    str(bin_dir / "createdb"),
                    "-h",
                    "localhost",
                    "-p",
                    str(port),
                    "-U",
                    "retailos",
                    db_name,
                ],
                capture_output=True,
                check=False,
            ).returncode
            == 0
        ):
            break
        time.sleep(0.2)
    os.environ.setdefault("RETAILOS_PG_BIN", str(bin_dir))
    return f"postgresql+psycopg://retailos@localhost:{port}/{db_name}"
