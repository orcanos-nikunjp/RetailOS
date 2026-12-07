# 0005. Real PostgreSQL for tests without Testcontainers on developer machines

- Status: accepted
- Date: 2026-12-07

## Context
The spec asks for integration tests against real PostgreSQL via Testcontainers. Docker is not available on every
developer machine (it wasn't on the build machine).

## Decision
- `tests/pgcluster.py` starts a throwaway PostgreSQL 17 cluster (initdb + pg_ctl) in a temp folder from
  `RETAILOS_PG_BIN` or `tools/pgsql/bin`, then deletes it.
- If `TEST_DATABASE_URL` is set (CI uses a `postgres:17` service container), that database is used instead.
- Never SQLite: every test runs against real PostgreSQL.

## Consequences
- Same real-database guarantee as Testcontainers, no Docker needed.
- Developers need PostgreSQL 17 binaries; the README says where.
