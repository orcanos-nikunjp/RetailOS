# Manual backup on Windows (the worker already takes one every night after 02:00).
# Usage: .\deploy\scripts\backup.ps1 [-OutDir .\backups]
param([string]$OutDir = ".\backups")
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
New-Item -ItemType Directory -Force $OutDir | Out-Null
$file = Join-Path $OutDir ("retailos-{0}-manual.dump" -f (Get-Date -Format "yyyyMMdd-HHmmss"))
docker compose exec -T db sh -c "pg_dump -U retailos -d retailos --format=custom --compress=9 > /tmp/manual.dump && pg_restore --list /tmp/manual.dump > /dev/null"
docker compose cp db:/tmp/manual.dump $file
Write-Output "Backup written and verified: $file"
