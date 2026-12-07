#!/usr/bin/env sh
# Restore a backup file over the current database. Stops the app first; everything after the backup is lost.
# Usage: deploy/scripts/restore.sh path/to/file.dump
set -eu
cd "$(dirname "$0")/.."
file="${1:?usage: restore.sh path/to/file.dump}"
printf 'This replaces ALL current data with %s. Type RESTORE to continue: ' "$file"
read -r answer
[ "$answer" = "RESTORE" ] || { echo "Cancelled."; exit 1; }
docker compose stop api worker
docker compose exec -T db pg_restore -U retailos -d retailos --clean --if-exists --no-owner --single-transaction < "$file"
docker compose start api worker
echo "Restored from $file"
