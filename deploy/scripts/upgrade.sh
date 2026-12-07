#!/usr/bin/env sh
# Upgrade to a new version: back up first (release gate), then pull/build and restart. Migrations run on API start.
set -eu
cd "$(dirname "$0")/.."
./scripts/backup.sh
docker compose build --pull
docker compose up -d
docker compose ps
