# 0007. Authentication dependencies are the users module's published API

- Status: accepted
- Date: 2026-12-07

## Context
Every router needs the current actor and permission checks (`require(Perm.POS_BILL)`). Copying them into each module
would duplicate security code (DRY, and a security risk).

## Decision
`app.modules.users.api.deps` is the single allowed cross-module import of an `api` package. The architecture test
whitelists exactly this module.

## Consequences
Authorisation lives in one place and is tested once. Any other cross-module `api` import still fails the build.
