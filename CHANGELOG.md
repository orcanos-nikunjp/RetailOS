# Changelog

All notable changes are listed here. Versions follow [semantic versioning](https://semver.org).

## [Unreleased]

### Added
- Neon deployment: `neon.ts` declares Postgres, Neon Auth, the `uploads` Object Storage bucket and the `status`
  Neon Function (`functions/status`). `neon deploy` provisions them and writes `.env.local`.
- Password sign-in through Neon Auth when `NEON_AUTH_BASE_URL` is set (ADR 0012): email sign-in in the web app,
  JWTs verified against Neon Auth's JWKS, sign-in accounts created when the admin adds a user, a forced password
  change on first sign-in, `GET /auth/config`, `POST /auth/session`, `POST /auth/password-changed`. The PIN switch,
  approval PINs, roles and the audit log stay in RetailOS. Offline installs keep local passwords.
- Users have an email (sign-in with Neon Auth, optional otherwise); setup asks for the owner's email.
- Files (product photos, invoice PDFs, logos, campaign images) go to Neon Object Storage when `AWS_ENDPOINT_URL_S3`
  is set, so they survive restarts of the cloud container.

### Changed
- The API reads Neon's pooled `DATABASE_URL` when `RETAILOS_DATABASE_URL` is not set. Migrations and backups use the
  direct `DATABASE_URL_UNPOOLED` (or `RETAILOS_DATABASE_URL_DIRECT`); `pg_dump`/`pg_restore` get `sslmode` from the URL.

## [1.0.0] - 2026-12-07

First release: milestones 0–7 of the specification.

### Added
- Users, roles and permissions with password and PIN sign-in, per-role discount limits, admin PIN approval for
  actions above a limit, and an audit log (USR-01–05).
- Business profiles (clothing, grocery) with categories, attributes, item-code format and tax rates; export and
  import (SET-01, SET-02).
- Products with variants, barcodes, photos, AI description suggestions and label printing (INV-01–06).
- Stock intake on a phone with camera scanning; stock ledger; adjustments with reasons (INV-03, INV-04, INV-07–09).
- Billing: scan-to-bill, GST, line and bill discounts, automatic offers, coupons, split payments, hold and resume,
  receipts on the thermal printer, A4/PDF invoices, same-day cancel, returns with credit notes, and offline
  operation on the shop network (POS-01–13).
- Customers with OTP self-registration, consents, export and anonymisation, and segments (CUS-01–05, CUS-07).
- Offers (six types) and coupons, with stacking rules and a live preview (OFF-01–07).
- WhatsApp invoices and messages through a queue with retries and delivery status (WHA-01–06).
- Stock counts with several counters, offline scanning, sales during the count, and variance approval (CNT-01–05).
- Dashboard; sales, stock, GST and performance reports with CSV, Excel and PDF export; AI questions answered through a
  semantic layer with per-role field permissions (RPT-01–07).
- Customer feedback by link, and campaigns with AI-drafted messages, scheduling and results (FDB-01–05, PRM-01–05).
- Nightly verified backups, backup status and restore with PIN confirmation (SET-03–06).
- Docker Compose deployment with Caddy local HTTPS; backup, restore and upgrade scripts; CI workflow.
- Tests: 255 backend (including a Schemathesis contract test over every GET endpoint), 28 frontend, and 17 Playwright
  (critical journeys 1–10 and accessibility).

### Fixed (found by the end-to-end tests before release)
- Product edits were sent without `If-Match`; after an AI suggestion the editor kept a stale version.
- Two refreshes at once (React StrictMode) could sign the user out; refresh is now single-flight.
- Fast barcode scans could be dropped, or create two draft bills; scans are now processed in order.
- A slow discount dialog could close the payment dialog opened after it.
- F4 was blocked while a request was running; F9 forgot the bill even when the hold failed.
- The count variance list showed IDs instead of item codes and names.
- The OpenAPI document described error responses as `application/json`; they are `application/problem+json`.

### Known gaps
- Not yet run: k6 performance tests (NFR-01/02), Trivy image scan and OWASP ZAP baseline, manual tests on real
  printers, scanners and phones. CI defines the Trivy and gitleaks jobs, but they have not run yet.
- Optional cloud backup copy (SET-05) is not built; backups are written to a local drive.
- The Docker images and Compose file have not been built or started yet (no Docker on the build machine).
