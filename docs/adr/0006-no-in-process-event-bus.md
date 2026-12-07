# 0006. No in-process event bus in v1

- Status: accepted
- Date: 2026-12-07

## Context
The architecture rules allow modules to talk "through public application services or domain events". Every v1
reaction (stock decrement on a sale, a WhatsApp invoice after payment, offer usage counts) must happen in the same
transaction as the change, or be queued in it.

## Decision
Use direct application-service calls inside one unit of work, plus the outbox (ADR 0002) for anything that leaves
the building. No event bus.

## Consequences
- Simple to follow and debug: a stack trace shows the whole flow.
- The calling module knows its collaborators. If a module later becomes a service, its calls become events at that
  point (YAGNI until then).
