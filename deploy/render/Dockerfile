# syntax=docker/dockerfile:1.7
# Single-container RetailOS for cloud test hosting (Render free tier + Neon PostgreSQL):
# the API serves the built web app, and the worker runs in the same container.
# Build context is the repository root (see render.yaml).

FROM node:24-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.14-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1

# WeasyPrint (A4 invoices) needs Pango; pg_dump 18 (matches Neon) for the backup screen; tini reaps child processes.
RUN apt-get update && apt-get upgrade -y \
 && apt-get install -y --no-install-recommends curl ca-certificates gnupg tini libpango-1.0-0 libpangoft2-1.0-0 fonts-dejavu-core \
 && install -d /usr/share/postgresql-common/pgdg \
 && curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
 && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt $(. /etc/os-release && echo $VERSION_CODENAME)-pgdg main" > /etc/apt/sources.list.d/pgdg.list \
 && apt-get update && apt-get install -y --no-install-recommends postgresql-client-18 \
 && apt-get purge -y gnupg && apt-get autoremove -y && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY backend/pyproject.toml ./
COPY backend/app ./app
COPY backend/migrations ./migrations
COPY backend/alembic.ini ./
RUN pip install --upgrade pip setuptools && pip install ".[pdf]" \
 && python -m pip uninstall -y setuptools pip && rm -rf /usr/local/lib/python3.14/ensurepip/_bundled && useradd --system --uid 10001 --home /app retailos \
 && mkdir -p /data /backups && chown retailos /data /backups
COPY --from=web /web/dist ./web
COPY deploy/render/start.sh ./start.sh

USER retailos
ENV RETAILOS_ENV=production RETAILOS_WEB_DIR=/app/web RETAILOS_DATA_DIR=/data RETAILOS_BACKUP_DIR=/backups \
    RETAILOS_PG_BIN=/usr/lib/postgresql/18/bin
EXPOSE 10000
ENTRYPOINT ["tini", "--"]
CMD ["sh", "/app/start.sh"]
