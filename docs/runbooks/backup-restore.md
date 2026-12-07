# Runbook: backup and restore

## What happens automatically
- The worker takes a backup every night after 02:00 (shop time zone): a compressed `pg_dump` file in
  `RETAILOS_BACKUP_PATH`, checked by reading it back. Old files are not deleted automatically: remove ones older
  than you need (keep at least 30 days) when the drive fills.
- The dashboard and Settings > Backups show the last backup, and warn if none has succeeded in the last 26 hours.
- Product photos live in the `files` Docker volume. Copy them weekly (see below).

## Take a backup now
- In the app: Settings > Backups > "Back up now" (admin).
- From the server: `deploy/scripts/backup.sh` (Linux) or `.\deploy\scripts\backup.ps1` (Windows).

Copy backups off the machine regularly (USB drive or another computer). A backup on the same disk doesn't survive
a disk failure.

Photos:
```sh
docker run --rm -v retailos_files:/files -v "$PWD":/out alpine tar czf /out/files-$(date +%Y%m%d).tgz -C /files .
```

## Restore
Everything entered after the backup is lost. Do it out of hours.

**In the app** (admin): Settings > Backups > choose a backup > Restore. Type `RESTORE` and enter your PIN.

**From the server** (e.g. after reinstalling):
```sh
deploy/scripts/restore.sh /path/to/retailos-YYYYMMDD-HHMMSS.dump
```
The script stops `api` and `worker`, restores in a single transaction, and starts them again. If the backup is from
an older version, the API runs the migrations forward on start.

Restoring on a new machine also needs the original `RETAILOS_SECRET_KEY` in `.env`. Without it, saved integration
keys can't be read; enter them again in Settings > Integrations.

## Check after a restore
- [ ] Log in. The dashboard shows the expected last sale date.
- [ ] Look up a recent invoice and a product's stock.
- [ ] Take a fresh backup.

Critical journey 10 (`e2e/tests/j10-backup-restore.spec.ts`) tests this round trip automatically.
