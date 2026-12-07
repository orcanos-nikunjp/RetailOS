# Runbook: install RetailOS on the shop server

For: the person setting up the shop computer. Time: about 30 minutes.

## Before you start
- A Windows 10/11 or Linux computer that stays on during shop hours: 4 cores, 8 GB RAM, 50 GB free disk (NFR-08).
- Docker Desktop (Windows) or Docker Engine with the Compose plugin (Linux).
- A fixed IP address for this computer on the shop network (set a DHCP reservation in the router).
- Network thermal receipt printer and label printer, each with a fixed IP. USB-only printers need a print server.

## 1. Configure
```sh
cd retailos/deploy
cp .env.example .env
```
Edit `.env`:

| Setting | What to put |
| --- | --- |
| `RETAILOS_HOST` | The name tills and phones will use, e.g. `retailos.local`, or the server's IP |
| `POSTGRES_PASSWORD` | A long random password |
| `RETAILOS_JWT_SECRET` | `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `RETAILOS_SECRET_KEY` | `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` |
| `RETAILOS_BACKUP_PATH` | A folder on a second drive, e.g. `D:/RetailOS-backups` |

Keep a copy of `.env` somewhere safe and offline: without `RETAILOS_SECRET_KEY`, saved WhatsApp and AI keys in a
restored backup can't be decrypted.

## 2. Start
```sh
docker compose up -d --build
docker compose ps        # db, api, worker and web should be "running" / "healthy"
```
Database migrations run automatically when the API starts.

## 3. Trust the local certificate on each device
Caddy issues a certificate from its own local authority. Each till and phone must trust it once, or browsers will
warn and the PWA won't install or use the camera.
```sh
docker compose cp web:/data/caddy/pki/authorities/local/root.crt ./retailos-root.crt
```
- Windows: double-click `retailos-root.crt`, then Install Certificate > Local Machine > Trusted Root Certification
  Authorities.
- Android: Settings > Security > Encryption & credentials > Install a certificate > CA certificate.
- iPhone: AirDrop or email the file, install the profile, then Settings > General > About > Certificate Trust
  Settings > turn it on.

If `RETAILOS_HOST` is a name, not an IP, add it to the router's DNS or to each device's hosts file.

## 4. First-time setup
Open `https://<RETAILOS_HOST>` on the till. The setup wizard asks for the shop details, business profile
(clothing or grocery) and the first admin account. Then, in Settings:
1. Printers: receipt and label printer IP, port (usually 9100) and paper width. Use "Test print".
2. Integrations: WhatsApp Cloud API token and phone-number ID; AI key (optional; everything works with AI off).
3. Users: create employee accounts with PINs.

## 5. Check
- [ ] Log in on a till and on a phone; install the app from the browser menu on the phone.
- [ ] Ring up a test bill; the receipt prints; cancel the bill with the admin PIN.
- [ ] Settings > Backups > "Back up now" succeeds, and a file appears in `RETAILOS_BACKUP_PATH`.

## Troubleshooting
| Symptom | Check |
| --- | --- |
| Browser certificate warning | Step 3 not done on that device, or `RETAILOS_HOST` doesn't match the address typed |
| `api` keeps restarting | `docker compose logs api`: usually a missing secret in `.env`, or the database not ready |
| Receipt doesn't print | Printer IP/port in Settings; `Test-NetConnection <ip> -Port 9100` from the server |
| Phone camera won't start | Page must be HTTPS with a trusted certificate (step 3) |
