import { afterEach, describe, expect, it, vi } from "vitest";
import { mockFetch } from "@/test/helpers";
import { ApiError, api, refreshSession, setAccessToken, setApprovalHandler, setSessionExpiredHandler } from "./client";

afterEach(() => {
  vi.unstubAllGlobals();
  setAccessToken(null);
  setApprovalHandler(null);
});

describe("API client", () => {
  it("sends the bearer token and turns problem+json into ApiError with field errors", async () => {
    setAccessToken("tok");
    const { calls } = mockFetch([{ method: "POST", path: "/customers", status: 422, body: { title: "Check the form", status: 422, code: "VALIDATION_FAILED", errors: [{ field: "body.mobile", message: "Enter a valid 10-digit mobile number" }] } }]);
    const err = await api.post("/customers", { name: "A" }).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).code).toBe("VALIDATION_FAILED");
    expect((err as ApiError).fieldErrors()).toEqual({ mobile: "Enter a valid 10-digit mobile number" });
    expect(calls[0]!.headers.Authorization).toBe("Bearer tok");
  });

  it("refreshes once on 401 and retries the request", async () => {
    setAccessToken("old");
    const { calls } = mockFetch([
      { path: "/me", status: 401, body: { title: "Expired", status: 401 } },
      { method: "POST", path: "/auth/refresh", body: { accessToken: "new" } },
      { path: "/me", body: { id: "u1" } },
    ]);
    await expect(api.get("/me")).resolves.toEqual({ id: "u1" });
    expect(calls.at(-1)!.headers.Authorization).toBe("Bearer new");
  });

  it("signs out when the refresh fails", async () => {
    const expired = vi.fn();
    setSessionExpiredHandler(expired);
    mockFetch([
      { path: "/me", status: 401, body: { title: "Expired", status: 401 } },
      { method: "POST", path: "/auth/refresh", status: 401, body: { title: "No session", status: 401 } },
    ]);
    await expect(api.get("/me")).rejects.toBeInstanceOf(ApiError);
    expect(expired).toHaveBeenCalled();
  });

  it("asks for an admin PIN on APPROVAL_REQUIRED and retries with X-Approval-Pin", async () => {
    const handler = vi.fn().mockResolvedValueOnce("0000").mockResolvedValueOnce("1234");
    setApprovalHandler(handler);
    const { calls } = mockFetch([
      { method: "PATCH", path: "/lines/ln-1", status: 403, body: { title: "Approval needed", status: 403, code: "APPROVAL_REQUIRED" } },
      { method: "PATCH", path: "/lines/ln-1", status: 403, body: { title: "Wrong PIN", status: 403, code: "APPROVAL_PIN_INVALID" } },
      { method: "PATCH", path: "/lines/ln-1", body: { ok: true } },
    ]);
    await expect(api.patch("/invoices/i/lines/ln-1", { discount: { kind: "PERCENT", value: "30" } })).resolves.toEqual({ ok: true });
    expect(handler.mock.calls).toEqual([[false], [true]]);
    expect(calls[1]!.headers["X-Approval-Pin"]).toBe("0000");
    expect(calls[2]!.headers["X-Approval-Pin"]).toBe("1234");
  });

  it("reports a dropped connection as OFFLINE", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    const err = (await api.get("/me").catch((e: unknown) => e)) as ApiError;
    expect(err.code).toBe("OFFLINE");
    expect(err.status).toBe(0);
  });

  it("sends Idempotency-Key and If-Match when given", async () => {
    const { calls } = mockFetch([{ method: "POST", path: ":pay", body: {} }]);
    await api.post("/invoices/i:pay", {}, { idempotencyKey: "k-1", ifMatch: '"3"' });
    expect(calls[0]!.headers["Idempotency-Key"]).toBe("k-1");
    expect(calls[0]!.headers["If-Match"]).toBe('"3"');
  });

  it("shares one refresh between parallel callers (the server treats a reused refresh token as theft)", async () => {
    const { calls } = mockFetch([{ method: "POST", path: "/auth/refresh", body: { accessToken: "new" } }]);
    const results = await Promise.all([refreshSession(), refreshSession()]);
    expect(results).toEqual([true, true]);
    expect(calls.filter((c) => c.url.endsWith("/auth/refresh"))).toHaveLength(1);
  });
});
