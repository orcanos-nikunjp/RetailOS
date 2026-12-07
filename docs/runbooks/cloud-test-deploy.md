# Runbook: cloud test deployment (Render free + Neon free)

For testing RetailOS on the internet. This isn't the shop installation; for that, see install.md.

**What you get:** one HTTPS address with the web app, API and worker in one container (`deploy/render/Dockerfile`).
The database is on Neon. Phones can install the app and use the camera, because the site is HTTPS.

**Free-tier limits:**
- The app sleeps after 15 minutes without visits. The first visit after that takes about a minute.
- Disk isn't kept between restarts: uploaded product photos and backup files disappear on redeploy or restart.
  Data in the database is kept.
- Printers on your shop network can't be reached from the cloud.

## 1. Database: Neon (5 minutes)
1. Sign up at https://neon.tech (free plan).
2. Create a project: PostgreSQL **17**, region **AWS Asia Pacific (Singapore)**. It's next to Render's Singapore
   region, which keeps the app fast.
3. On the project dashboard, click **Connect**, turn **Connection pooling** on, and copy the connection string. It
   looks like `postgresql://user:password@ep-xxx-pooler.ap-southeast-1.aws.neon.tech/neondb?sslmode=require`.
   Keep it private.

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

## Updating
Push to `main`: Render rebuilds and redeploys on its own. Database migrations run on start.

## If something goes wrong
| Symptom | Check |
| --- | --- |
| Build fails | Render > the service > Events/Logs. Usually a typo in the repo; the build is the same as `deploy/render/Dockerfile`. |
| "Application failed to respond" | Logs: a wrong `RETAILOS_DATABASE_URL` shows as a connection error at `alembic upgrade head`. |
| Sign-in page shows the setup wizard | The demo data is still loading (see the logs for "Loading demo shop"); refresh in a minute. |
| Slow first page | The free app was asleep; it wakes in about a minute. |
