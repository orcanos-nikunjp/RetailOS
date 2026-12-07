# Runbook: cloud test deployment (Render free + Neon free)

For testing RetailOS on the internet. This isn't the shop installation; for that, see install.md.

**What you get:** one HTTPS address with the web app, API and worker in one container (`deploy/render/Dockerfile`).
The database is on Neon. Phones can install the app and use the camera, because the site is HTTPS.

**Free-tier limits:**
- The app sleeps after 15 minutes without visits. The first visit after that takes about a minute.
- Disk isn't kept between restarts: backup files disappear on redeploy or restart. Photos and invoices are kept
  when Neon Object Storage is configured (below); without it they disappear too. Data in the database is kept.
- Printers on your shop network can't be reached from the cloud.

## 1. Database: Neon (5 minutes)
1. Sign up at https://neon.tech (free plan).
2. Create a project: PostgreSQL **17**, region **AWS Asia Pacific (Singapore)**. It's next to Render's Singapore
   region, which keeps the app fast.
3. On the project dashboard, click **Connect**, turn **Connection pooling** on, and copy the connection string. It
   looks like `postgresql://user:password@ep-xxx-pooler.ap-southeast-1.aws.neon.tech/neondb?sslmode=require`.
   Keep it private.

### Neon services with the CLI (instead of steps 1-3 above)
The repository has a `neon.ts` that declares Postgres, Neon Auth, an `uploads` bucket and the `status` function.
```sh
npm i -g neon@latest && neon login
neon deploy                        # provisions everything and writes .env.local (secrets: never commit it)
cd backend && set -a && . ../.env.local && set +a && alembic upgrade head   # migrations use the direct URL
```
Copy these from `.env.local` into Render (Environment): `DATABASE_URL` as `RETAILOS_DATABASE_URL`,
`DATABASE_URL_UNPOOLED` as `RETAILOS_DATABASE_URL_DIRECT`, `NEON_AUTH_BASE_URL`, `NEON_AUTH_JWKS_URL` and the four
`AWS_*` values. Set `RETAILOS_NEON_AUTH_ORIGIN` to the Render address and trust it in Neon Auth:
`neon neon-auth domain add https://retailos-xxxx.onrender.com`.

What changes with Neon:
- **Sign-in** is by email and password through Neon Auth (ADR 0012). The owner's email is asked in the setup
  wizard; staff get an email and a first password from the owner and must change it at first sign-in. The PIN
  switch on the counter works as before. The demo shop's logins are `admin@retailos-demo.example` / `Admin1234`
  and `asha@retailos-demo.example` / `Asha12345`.
- **Photos, invoices and logos** go to the `uploads` bucket, so they survive restarts.
- **Status:** `GET https://<branch-id>-status.compute...neon.tech/` (`neon functions list` shows the URL) with a
  shop admin's sign-in token returns database latency, schema version and the WhatsApp/AI outbox counts.
- **Backups** with `pg_dump` need a client at least as new as the Neon server (PostgreSQL 18 at the time of writing);
  Neon's own point-in-time restore covers the cloud database.

## 2. Code on GitHub (5 minutes)
Render deploys from a Git repository.
1. On https://github.com/new, create a **private** repository, e.g. `retailos`. Don't add a README.
2. In the `retailos` folder:
   ```sh
   git remote add origin https://github.com/<you>/retailos.git
   git push -u origin main
   ```

## 3. App: Render (5 minutes, then about 10 minutes of building)
1. Sign up at https://render.com with your GitHub account.
2. **New > Blueprint**, then choose the `retailos` repository. Render reads `render.yaml`.
3. When asked for `RETAILOS_DATABASE_URL`, paste the Neon connection string. Render generates the two secrets
   itself.
4. Click **Apply**. The first build takes about 10 minutes.
5. Open the address Render shows (`https://retailos-xxxx.onrender.com`). The first start loads a demo clothing shop
   in the background, which takes a few minutes. Then sign in:
   - Owner: `admin` / `Admin1234`, PIN `1234`
   - Cashier: `asha` / `Asha12345`, PIN `5678`

   **Change these passwords** in Settings > Users: the site is public.

To start empty with the setup wizard instead, set `RETAILOS_DEMO_SEED` to `0` in Render (Environment) before the
first start.

## Updating: the deployment pipeline
`.github/workflows/deploy.yml` runs on every push to `main`:
1. The full CI gate (`ci.yml`): lint, types, module boundaries, security scans, backend tests with the 80% coverage
   gate, frontend tests and build, end-to-end journeys, and image scans.
2. Only if all of it passes, the `production` environment's Render deploy hook deploys exactly that commit.
   Render's own auto-deploy is off (`render.yaml`), so untested code never goes live.
3. It waits until Render reports the deploy live, then smoke-tests the site.

Database migrations run when the new version starts.

One-time setup, after the Render service exists. In GitHub, go to the repository's Settings > Environments >
**production**:
| Kind | Name | Where to get it |
| --- | --- | --- |
| Secret | `RENDER_DEPLOY_HOOK_URL` | Render > retailos > Settings > Deploy Hook (required) |
| Secret | `RENDER_API_KEY` | Render > Account settings > API Keys (lets the pipeline wait for the result) |
| Variable | `RENDER_APP_URL` | The service address, e.g. `https://retailos-xxxx.onrender.com` |

To redeploy without a code change, go to Actions > Deploy > Run workflow.

## If something goes wrong
| Symptom | Check |
| --- | --- |
| Build fails | Render > the service > Events/Logs. Usually a typo in the repo; the build is the same as `deploy/render/Dockerfile`. |
| "Application failed to respond" | Logs: a wrong `RETAILOS_DATABASE_URL` shows as a connection error at `alembic upgrade head`. |
| Sign-in page shows the setup wizard | The demo data is still loading (see the logs for "Loading demo shop"); refresh in a minute. |
| Slow first page | The free app was asleep; it wakes in about a minute. |
