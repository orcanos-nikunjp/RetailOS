# CLAUDE.md: rules for AI assistants working on RetailOS

The source of truth is `../RetailOS – Requirements Specification for AI-Assisted Build.md`. Build only what it
asks for. If a requirement is unclear or conflicts with another, stop and ask, then record the answer in `docs/adr/`.

## Architecture (enforced by CI)
- Modular monolith. Backend modules live in `backend/app/modules/<module>/{api,application,domain,infrastructure}`.
- Dependencies point inward: `api → application → domain ← infrastructure`. Domain code imports no SQLAlchemy,
  FastAPI, httpx, anthropic or psycopg (`lint-imports`).
- A module uses another module only through its `application` services or `domain` types. Never read another
  module's tables or import its `infrastructure`/`api` (`tests/unit/test_architecture.py`). Exceptions, each with an
  ADR: `users.api.deps` for auth dependencies (ADR 0007), and the reports read model (ADR 0008).
- External services sit behind interfaces with fakes: `AIProvider`, `MessagingGateway`, `PrinterDriver`,
  `FileStorage`. No test calls a real external service.
- Background work is an outbox row in the same transaction, picked up by `python -m app.worker` (ADR 0002).

## Conventions
- Money is `Decimal` (`app/shared/kernel/money.py`), never float. Timestamps are timezone-aware. IDs are UUIDv7.
- Each business rule lives in one place: GST and rounding (`pos/domain`), offers (`offers/domain/engine.py`),
  item codes (`catalogue/domain`). Search before you write a helper.
- No business-type logic, tax rates, codes or categories in core code: they come from the business profile.
- API: `/api/v1`, camelCase JSON bodies via `ApiModel`, snake_case query parameters (ADR 0009).
  - Errors are RFC 9457 problem+json, raised as `DomainError` subclasses with a stable `code`.
  - `If-Match` for updates to versioned resources; `Idempotency-Key` for payments and other money-moving POSTs.
  - `X-Approval-Pin` for actions above a role's limit.
- Every data change writes an audit entry. Never log passwords, tokens, OTPs or customer personal data.
- Database changes are Alembic migrations in `backend/migrations/versions`, backward compatible with the previous
  release. `test_migrations_match_models` fails if models and migrations drift.
- Frontend: features in `frontend/src/features/<module>`; server state through TanStack Query; API types are
  generated, so never hand-write a type for an API payload. User-visible text goes through `t()` where a key exists.

## Workflow for each change
1. Name the requirement IDs and acceptance criteria you are implementing.
2. Change the API and its tests first. Tag tests with `@pytest.mark.req("POS-04")` / `@pytest.mark.journey(3)`, or
   with the ID in the Vitest/Playwright test title.
3. Implement until the tests pass. Never weaken or delete a test to make it pass. Every bug fix gets a test that
   would have caught it.
4. If the API changed: `cd backend && PYTHONPATH=. python scripts/export_openapi.py`, then
   `cd frontend && npm run gen:api`.
5. Run the checks below. Update `CHANGELOG.md`, and the user guide or runbooks when behaviour changes.
6. Add no dependency without saying why; confirm the package name exists and is maintained.

## Checks (all must pass; CI runs the same)
```sh
# backend/  (Python 3.14; venv in backend/.venv)
ruff check . && ruff format --check .
mypy app
lint-imports
bandit -q -r app -lll && pip-audit --skip-editable
python -m pytest --cov=app --cov-fail-under=80      # real PostgreSQL: TEST_DATABASE_URL or RETAILOS_PG_BIN

# frontend/
npm run lint && npm run typecheck && npm test && npm run build

# e2e/  (starts its own backend on :8000 and Vite on :5173)
npx playwright test
```

## Gotchas
- Windows with a lowercase `d:` working directory makes Vitest load twice and find no tests. Always use
  `npm test` (it runs `scripts/vitest.mjs`), not `npx vitest`.
- WeasyPrint needs GTK; without it PDFs use the fpdf2 fallback (ADR 0004). Both must keep working.
- FastAPI session dependency: `Depends(get_session, scope="function")`, so the transaction commits before the
  response is sent.
- POS screen: scans are serialised; the Add button is never disabled (a disabled submit button drops
  Enter-from-scanner).
