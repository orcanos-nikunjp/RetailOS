# 0008. Reports read other modules' tables through a semantic layer

- Status: accepted
- Date: 2026-12-07

## Context
Reports (RPT-01–07) and AI text-to-report (RPT-06) aggregate invoices, lines, stock and customers. Going through
every module's services row by row would not meet NFR-02 (reports within seconds at 50,000 products).

## Decision
- The reports module is a read model. It may run read-only SQL across tables, but only via its semantic layer: a
  whitelist of entities, fields, measures and joins in `reports/domain`.
- AI plans are JSON validated against that whitelist. The model never writes SQL. Values are always bound
  parameters. Permissions are applied per field, so an employee can't reach margin or customer data through AI.
- This is the only module that reads others' tables, and it never writes them.

## Consequences
Fast reports and safe AI queries. A schema change in another module may need a semantic-layer update; the report
tests catch it.
