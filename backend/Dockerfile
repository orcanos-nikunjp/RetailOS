# syntax=docker/dockerfile:1.7
# RetailOS API and worker image. Python 3.14 (uuid7 is in the standard library from 3.14).
FROM python:3.14-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1

# WeasyPrint (A4 invoices) needs Pango; pg_dump/pg_restore 17 for backups; tini reaps child processes.
RUN apt-get update && apt-get upgrade -y \
 && apt-get install -y --no-install-recommends curl ca-certificates gnupg tini libpango-1.0-0 libpangoft2-1.0-0 fonts-dejavu-core \
 && install -d /usr/share/postgresql-common/pgdg \
 && curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
 && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt $(. /etc/os-release && echo $VERSION_CODENAME)-pgdg main" > /etc/apt/sources.list.d/pgdg.list \
 && apt-get update && apt-get install -y --no-install-recommends postgresql-client-17 \
 && apt-get purge -y gnupg && apt-get autoremove -y && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml ./
COPY app ./app
COPY migrations ./migrations
COPY alembic.ini ./
RUN pip install --upgrade pip setuptools && pip install ".[pdf]" \
 && python -m pip uninstall -y setuptools pip && rm -rf /usr/local/lib/python3.14/ensurepip/_bundled && useradd --system --uid 10001 --home /app retailos && mkdir -p /data && chown retailos /data

USER retailos
ENV RETAILOS_DATA_DIR=/data RETAILOS_BACKUP_DIR=/backups RETAILOS_PG_BIN=/usr/lib/postgresql/17/bin
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 CMD curl -fsS http://127.0.0.1:8000/api/v1/health || exit 1
ENTRYPOINT ["tini", "--"]
# Migrations run first, then the API. The worker service overrides the command.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'"]
