#!/bin/sh
# Container start: migrate, start the API at once (the host waits for the port), and in the background load the
# demo shop on an empty database (RETAILOS_DEMO_SEED=1) and then run the worker.
set -e
alembic upgrade head

(
  if [ "${RETAILOS_DEMO_SEED:-0}" = "1" ]; then
    if python -c "import sys; from app import bootstrap; from app.shared.db.base import session_factory; sys.exit(0 if bootstrap.is_set_up(session_factory()()) else 1)"; then
      echo "Database already set up; demo data not loaded."
    else
      echo "Loading demo shop..." && python -m app.seed --profile clothing --products 120 --days 30 --bills-per-day 10
    fi
  fi
  exec python -m app.worker
) &

exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-10000}" --proxy-headers --forwarded-allow-ips='*'
