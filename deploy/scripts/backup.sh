#!/usr/bin/env sh
# Manual backup outside the app (the worker already takes one every night after 02:00).
# Usage: deploy/scripts/backup.sh [output-dir]
set -eu
cd "$(dirname "$0")/.."
out="${1:-./backups}"
mkdir -p "$out"
file="$out/retailos-$(date +%Y%m%d-%H%M%S)-manual.dump"
docker compose exec -T db pg_dump -U retailos -d retailos --format=custom --compress=9 > "$file"
docker compose exec -T db pg_restore --list < "$file" > /dev/null   # verify the archive reads back
echo "Backup written and verified: $file"
