/**
 * RetailOS status function (Neon Functions). Runs next to the branch's Postgres and answers "is the shop's
 * cloud database healthy, migrated, and is the WhatsApp/AI outbox draining?" for the owner or an uptime monitor.
 *
 * The URL is public, so every request must carry a Neon Auth JWT (the same token the web app sends to the API),
 * and the token's user must be an active RetailOS user whose role has `settings.manage`.
 */
import { attachDatabasePool } from "@neon/functions";
import { createRemoteJWKSet, jwtVerify } from "jose";
import { Pool } from "pg";

// Neon injects DATABASE_URL (pooled), NEON_AUTH_JWKS_URL and NEON_AUTH_BASE_URL on the branch.
const pool = new Pool({ connectionString: process.env.DATABASE_URL, max: 5 });
attachDatabasePool(pool);

const jwks = createRemoteJWKSet(new URL(process.env.NEON_AUTH_JWKS_URL!));
const issuer = new URL(process.env.NEON_AUTH_BASE_URL!).origin;

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });

async function authorise(request: Request): Promise<string | null> {
  const header = request.headers.get("Authorization") ?? "";
  if (!header.startsWith("Bearer ")) return null;
  try {
    const { payload } = await jwtVerify(header.slice(7), jwks, { issuer, audience: issuer });
    if (!payload.sub) return null;
    const { rows } = await pool.query<{ username: string }>(
      `SELECT u.username FROM users."user" u
         JOIN users.role_permission rp ON rp.role_id = u.role_id
        WHERE u.auth_user_id = $1 AND u.is_active AND rp.permission_code = 'settings.manage'`,
      [payload.sub],
    );
    return rows[0]?.username ?? null;
  } catch {
    return null;
  }
}

export default {
  async fetch(request: Request): Promise<Response> {
    if (request.method !== "GET") return json(405, { title: "Method not allowed", status: 405 });
    const user = await authorise(request);
    if (!user) return json(401, { title: "Sign in as a shop admin", status: 401, code: "UNAUTHORIZED" });

    const started = performance.now();
    const [version, outbox] = await Promise.all([
      pool.query<{ version_num: string }>("SELECT version_num FROM core.alembic_version"),
      pool.query<{ status: string; n: string }>(
        "SELECT status, count(*)::text AS n FROM messaging.message GROUP BY status",
      ),
    ]);
    return json(200, {
      status: "ok",
      checkedBy: user,
      branch: process.env.NEON_BRANCH ?? null,
      database: { latencyMs: Math.round(performance.now() - started), schemaVersion: version.rows[0]?.version_num },
      outbox: Object.fromEntries(outbox.rows.map((r) => [r.status, Number(r.n)])),
    });
  },
};
