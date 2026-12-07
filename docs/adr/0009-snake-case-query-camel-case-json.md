# 0009. camelCase JSON bodies, snake_case query parameters

- Status: accepted
- Date: 2026-12-07

## Context
The web client is TypeScript (camelCase). FastAPI derives query parameter names from Python arguments.

## Decision
- JSON request and response bodies use camelCase (Pydantic alias generator in `ApiModel`).
- Query parameters stay snake_case (`date_from`, `group_by`).
- The generated TypeScript types (`npm run gen:api`) carry both exactly, so the client can't drift.

## Consequences
Both conventions appear in the API. It is documented here and enforced by the generated types and the contract test.
