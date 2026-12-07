# Runbook: upgrade to a new version

1. Read the CHANGELOG entry for the new version.
2. Pick a quiet time; make sure no bill is in progress (held bills survive the upgrade).
3. Get the new release into `retailos/` (git pull or unzip over the old folder; keep `deploy/.env`).
4. Set `RETAILOS_VERSION` in `deploy/.env`.
5. Run `deploy/scripts/upgrade.sh`. It takes and verifies a backup first (release gate), then rebuilds and restarts.
   Migrations run when the API starts and are backward compatible with the previous release.
6. Check: `docker compose ps` shows everything healthy; log in; ring up and cancel a test bill.

**Roll back**: put the previous release's files back, set the old `RETAILOS_VERSION`, run
`docker compose up -d --build`, then restore the backup taken in step 5 (see backup-restore.md).
