# RetailOS

Point of sale, inventory, customers, offers, WhatsApp invoices, stock counts and reports for a single shop, running
on one computer on the shop's own network. Billing keeps working without the internet. Clothing and grocery
business profiles are included, and other shop types are configured, not coded.

- **Shop staff**: [user guide](docs/user-guide/README.md)
- **Installing at a shop**: [install runbook](docs/runbooks/install.md), [backup and restore](docs/runbooks/backup-restore.md),
  [upgrade](docs/runbooks/upgrade.md), [common problems](docs/runbooks/incidents.md)
- **Developers**: read on, then [CLAUDE.md](CLAUDE.md) (working rules) and [docs/adr](docs/adr/) (decisions)

## Architecture
A modular monolith: one FastAPI backend split into 13 modules with enforced boundaries, one PostgreSQL 17 database,
a worker process for WhatsApp, campaigns and backups, and a React + TypeScript web app that installs on phones as a
PWA. Caddy serves the app over local HTTPS. See [ADR 0001](docs/adr/0001-modular-monolith.md).

```
retailos/
  backend/    FastAPI app (app/modules/<module>/{api,application,domain,infrastructure}), Alembic, pytest
  frontend/   React 19 + Vite + Tailwind + TanStack Query, Vitest
  e2e/        Playwright: the 10 critical journeys + accessibility (axe)
  deploy/     docker-compose.yml, .env.example, backup/restore/upgrade scripts
  docs/       adr/, api/openapi.json (the contract), user-guide/, runbooks/
```

## Run it for development
**Windows, one click:** `start-retailos.bat` starts a local PostgreSQL (port 5433, data in `.devdata/`), applies the
migrations, loads a demo shop the first time, starts the API, worker and web app, and opens the browser.
`stop-retailos.bat` stops them all. Use `start-retailos.bat nodemo` on the first run to get the setup wizard
instead of demo data.

Manual steps, prerequisites: Python 3.14, Node 24, PostgreSQL 17 (a server, or just the binaries for tests).

```sh
# Backend
cd backend
python -m venv .venv && .venv/Scripts/activate        # Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"                               # add ,pdf for WeasyPrint if GTK/Pango is installed
export RETAILOS_DATABASE_URL=postgresql+psycopg://retailos:retailos@localhost:5432/retailos
alembic upgrade head
python -m app.seed --profile clothing                 # optional demo shop: 500 products, 6 months of bills
uvicorn app.main:app --reload                         # http://localhost:8000/api/docs
python -m app.worker                                  # in a second terminal

# Frontend
cd frontend
npm install
npm run dev                                           # http://localhost:5173 (proxies /api to :8000)
```
On first open, the setup wizard creates the shop and the admin account (unless you seeded).

## Tests
| Suite | Command | Count |
| --- | --- | --- |
| Backend unit, integration, API, journeys, contract (Schemathesis) | `cd backend && python -m pytest --cov=app` | 255 tests, 92% coverage |
| Frontend unit and component | `cd frontend && npm test` | 28 tests |
| End to end (desktop + Pixel 7) | `cd e2e && npm install && npx playwright install chromium && npx playwright test` | 10 journeys + 7 accessibility checks |

Backend tests always use real PostgreSQL: set `TEST_DATABASE_URL`, or `RETAILOS_PG_BIN` to a PostgreSQL 17 `bin`
folder, and a throwaway cluster is started ([ADR 0005](docs/adr/0005-portable-postgres-for-tests.md)). AI, WhatsApp
and printers are faked in every test.

## Install at a shop
```sh
cd deploy && cp .env.example .env    # fill in the secrets
docker compose up -d --build
```
Then follow [docs/runbooks/install.md](docs/runbooks/install.md) to trust the local certificate on each device.

## API
Versioned REST at `/api/v1`. The contract is [docs/api/openapi.json](docs/api/openapi.json); the frontend's types are
generated from it (`npm run gen:api`). Errors are RFC 9457 problem details. Interactive docs are at `/api/docs`
outside production.
