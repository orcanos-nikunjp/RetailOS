# 0011. Error responses documented as application/problem+json

- Status: accepted
- Date: 2026-12-07

## Context
All errors are RFC 9457 problem details (`application/problem+json`, with a stable `code` and a `traceId`).
FastAPI's generated OpenAPI documents 422 as `application/json` with its own schema. The Schemathesis contract
test found this mismatch.

## Decision
`problems.document(app)` post-processes the OpenAPI document: it replaces each 422 response with a `Problem`
schema, adds a `default` problem response to every operation, and drops FastAPI's `HTTPValidationError`. File
responses (report exports, invoice PDF, images) declare their binary media types.

## Consequences
The contract matches what clients receive. `tests/contract` keeps it that way for every GET endpoint.
