# 0001. Modular monolith with enforced boundaries

- Status: accepted
- Date: 2026-12-07

## Context
The spec (Architecture) asks for one backend, one PostgreSQL database and one web app, with 13 modules that could
later become services. A small shop server runs everything; operations must stay simple (KISS).

## Decision
- One FastAPI app; each module under `app/modules/<module>/{api,application,domain,infrastructure}`.
- Modules call each other only through `application` services (or domain types/constants). No module reads another
  module's tables or imports its `infrastructure`.
- Enforced twice: `import-linter` (domain imports no framework) and `tests/unit/test_architecture.py`
  (cross-module imports only into `application`/`domain`).
- One published exception: `app.modules.users.api.deps` (the `current_actor` / `require(Perm…)` dependencies) is
  the users module's API for every router. See ADR 0007.

## Consequences
- A boundary break fails CI, not code review.
- Cross-module reads go through service calls, which costs a few extra queries on some screens. Acceptable at
  shop scale; the reports read model is the one deliberate exception (ADR 0008).
