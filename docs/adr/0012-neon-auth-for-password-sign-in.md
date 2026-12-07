# 0012. Password sign-in through Neon Auth; RetailOS keeps roles, PINs and the audit log

- Status: accepted
- Date: 2026-12-07

## Context
The cloud deployment moved to Neon (Postgres, Object Storage, Functions, Auth). The owner decided that sign-in
should use Neon Auth (Managed Better Auth) instead of RetailOS's own passwords. The specification also requires:
- USR-04: password sign-in, a quick PIN switch on the billing counter, and a forced password change on first login.
- USR-01: the admin creates users and assigns roles and stores.
- NFR-04 / POS-13: billing must not depend on the internet in a shop installation.

Neon Auth has no PIN sign-in, can't run offline, and lets the browser change a password only with the current one.

## Decision
- **Passwords and password sessions live in Neon Auth** when `NEON_AUTH_BASE_URL` is set. The web app signs in with
  `@neon/auth` (email and password) and sends the session's 15-minute EdDSA JWT as `Authorization: Bearer`. The API
  verifies it against `NEON_AUTH_JWKS_URL` (issuer and audience = the Neon Auth origin) and maps `sub` to
  `users.user.auth_user_id`. `/auth/login` answers `PASSWORD_LOGIN_MOVED`.
- **Accounts are created by RetailOS, not by self sign-up.** When an admin creates a user (or the setup wizard
  creates the owner), the API calls Neon Auth `POST /sign-up/email` with the first password and stores the returned
  id. Linking is by that id only, never by email, so nobody can claim an account by signing up with someone's email.
  Users created before Neon Auth are linked when an admin gives them an email and a temporary password.
- **RetailOS keeps** roles, permissions, limits, stores, approval PINs, the PIN switch (RetailOS-issued HS256 token,
  refresh cookie and 15-minute idle timeout as before) and the audit log (`login` with `via: neon_auth`).
- **First-login change** (USR-04): the web app calls Neon Auth `changePassword`, then `POST /auth/password-changed`.
- **Offline shop installs** (no `NEON_AUTH_BASE_URL`) keep local Argon2id passwords. `GET /auth/config` tells the
  web app which mode is active, so one build serves both.
- The identity provider sits behind the `IdentityProvider` port (`users/domain/identity.py`); tests use
  `tests/fake_identity.py`, which signs real Ed25519 JWTs. No test calls Neon.

## Consequences
- In Neon mode, signing in needs the internet. Billing on an already signed-in counter needs the cloud database
  anyway, so NFR-04 holds only for offline installs.
- An admin can no longer set a password for a linked user (`PASSWORD_RESET_SELF_SERVICE`) and can't change a linked
  user's email (`EMAIL_LOCKED`). Password reset by email needs custom SMTP on Neon Auth (production checklist).
- After a PIN switch the web app signs the previous person out of Neon Auth, so a reload can't bring them back.
- Production origins must be added as Neon Auth trusted domains (`neon neon-auth domain add https://…`), and
  `RETAILOS_NEON_AUTH_ORIGIN` must be one of them for server-side account creation.
- `users.user.password_hash` is now nullable; the column and `refresh_session` stay for PIN sessions and offline mode.
