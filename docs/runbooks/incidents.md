# Runbook: common problems during shop hours

| Problem | First steps |
| --- | --- |
| Internet down | Billing, stock and counts keep working on the shop network. WhatsApp messages and AI wait in the queue and send when the internet returns. Nothing to do. |
| Server unreachable from tills | Is the server on? `docker compose ps`. Restart with `docker compose up -d`. A phone in a stock count keeps its scans offline and uploads them later. |
| WhatsApp messages not arriving | Settings > WhatsApp: check status, failures and the token expiry. Failed messages retry automatically, then show "failed" with the reason. |
| "Backup overdue" warning | Settings > Backups > "Back up now". If it fails, check free space on the backup drive and `docker compose logs worker`. |
| Someone forgot their PIN | An admin resets it in Settings > Users. |
| Error message shows a reference like `traceId 6bdf…` | `docker compose logs api | grep <traceId>` finds the full error. |

Logs: `docker compose logs --since 1h api worker`. The logs are JSON lines and never contain passwords, tokens, OTPs
or customer personal data (rule 9).
