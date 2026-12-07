# 0002. Outbox table and a polling worker instead of Procrastinate

- Status: accepted
- Date: 2026-12-07

## Context
The stack table names Procrastinate as the PostgreSQL-backed job queue. The background work in v1 is narrow:
WhatsApp sends (with retry), due campaigns, and the nightly backup. Procrastinate is async-first; the app is
synchronous SQLAlchemy, and a second queue framework would add a dependency for three small job types.

## Decision
- Work to do is a row (`messages` with `status=QUEUED`, `campaigns` with `scheduled_at`), written in the same
  transaction as the business change (a transactional outbox).
- `python -m app.worker` polls every 5 s and claims rows with `SELECT … FOR UPDATE SKIP LOCKED`, so several workers
  are safe. The next retry time (`next_attempt_at`) and the attempt count are stored on the row.
- The spec's intent is kept: PostgreSQL only, no Redis, billing never waits on the internet.

## Consequences
- No extra dependency. Each job type is a few lines in `worker.py`.
- No generic job dashboard. Message status is visible in Settings > WhatsApp and the campaign results screen.
- If background job types multiply (scheduled reports, image processing at scale), revisit Procrastinate.
