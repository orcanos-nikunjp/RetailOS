import type { components } from "./schema";

export type Schemas = components["schemas"];

export interface Problem {
  title: string;
  status: number;
  code?: string;
  traceId?: string;
  errors?: Array<{ field: string; message: string }>;
  [key: string]: unknown;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly problem: Problem;

  constructor(problem: Problem) {
    super(problem.title || "Something went wrong");
    this.status = problem.status;
    this.code = problem.code ?? "ERROR";
    this.problem = problem;
  }

  fieldErrors(): Record<string, string> {
    const out: Record<string, string> = {};
    for (const e of this.problem.errors ?? []) out[e.field.split(".").pop() ?? e.field] = e.message;
    return out;
  }
}

export const BASE = "/api/v1";

let accessToken: string | null = null;
let refreshing: Promise<boolean> | null = null;
let onSessionExpired: () => void = () => undefined;
let approvalHandler: ((retry: boolean) => Promise<string | null>) | null = null;
let tokenRefresher: (() => Promise<string | null>) | null = null;

export function setAccessToken(token: string | null): void {
  accessToken = token;
}
export function getAccessToken(): string | null {
  return accessToken;
}
export function setSessionExpiredHandler(fn: () => void): void {
  onSessionExpired = fn;
}
/**
 * Neon Auth sessions: a fresh short-lived JWT comes from the sign-in service, not from the refresh cookie.
 * Null goes back to the RetailOS refresh cookie (PIN switch, offline installs).
 */
export function setTokenRefresher(fn: (() => Promise<string | null>) | null): void {
  tokenRefresher = fn;
}
/** Registered by the PIN dialog: asked for an admin PIN when the server answers APPROVAL_REQUIRED. */
export function setApprovalHandler(fn: ((retry: boolean) => Promise<string | null>) | null): void {
  approvalHandler = fn;
}

export function newIdempotencyKey(): string {
  return crypto.randomUUID();
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  form?: FormData;
  query?: Record<string, string | number | boolean | null | undefined>;
  headers?: Record<string, string>;
  /** Reuse the same key when retrying one user action (pay, return, stock intake). */
  idempotencyKey?: string;
  ifMatch?: string;
  approvalPin?: string;
  /** Return the raw Response (downloads, ETag). */
  raw?: boolean;
}

function buildUrl(path: string, query?: RequestOptions["query"]): string {
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(query ?? {})) {
    if (v !== undefined && v !== null && v !== "") params.set(k, String(v));
  }
  const qs = params.toString();
  return `${BASE}${path}${qs ? `?${qs}` : ""}`;
}

async function toProblem(res: Response): Promise<Problem> {
  try {
    const body = (await res.json()) as Partial<Problem>;
    return { title: body.title ?? res.statusText, status: res.status, ...body } as Problem;
  } catch {
    return { title: res.status >= 500 ? "The shop server had a problem" : res.statusText, status: res.status };
  }
}

/**
 * Exchange the refresh cookie for a new access token. Concurrent callers share one request: the server rotates
 * refresh tokens and treats a second use of the same token as theft, so two parallel refreshes would sign the
 * user out.
 */
export async function refreshSession(): Promise<boolean> {
  refreshing ??= (async () => {
    try {
      if (tokenRefresher) {
        accessToken = await tokenRefresher();
        return Boolean(accessToken);
      }
      const res = await fetch(`${BASE}/auth/refresh`, { method: "POST", credentials: "include" });
      if (!res.ok) return false;
      const data = (await res.json()) as { accessToken: string };
      accessToken = data.accessToken;
      return true;
    } catch {
      return false;
    }
  })().finally(() => {
    // Callers waiting on this refresh share it; the next 401 starts a fresh one.
    refreshing = null;
  });
  return refreshing;
}

export async function request<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const send = async (pin?: string): Promise<Response> => {
    const headers: Record<string, string> = { Accept: "application/json", ...opts.headers };
    if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
    if (opts.body !== undefined) headers["Content-Type"] = "application/json";
    if (opts.idempotencyKey) headers["Idempotency-Key"] = opts.idempotencyKey;
    if (opts.ifMatch) headers["If-Match"] = opts.ifMatch;
    if (pin ?? opts.approvalPin) headers["X-Approval-Pin"] = (pin ?? opts.approvalPin) as string;
    try {
      return await fetch(buildUrl(path, opts.query), {
        method: opts.method ?? "GET",
        headers,
        credentials: "include",
        body: opts.form ?? (opts.body !== undefined ? JSON.stringify(opts.body) : undefined),
      });
    } catch {
      throw new ApiError({ title: "Can't reach the shop server. Check the shop Wi-Fi.", status: 0, code: "OFFLINE" });
    }
  };

  let res = await send();
  if (res.status === 401 && !path.startsWith("/auth/")) {
    if (await refreshSession()) res = await send();
    else onSessionExpired();
  }
  if (res.status === 403 && approvalHandler) {
    const problem = await toProblem(res.clone());
    if (problem.code === "APPROVAL_REQUIRED" || problem.code === "APPROVAL_PIN_INVALID") {
      let pin = await approvalHandler(false);
      while (pin) {
        res = await send(pin);
        if (res.status !== 403) break;
        const again = await toProblem(res.clone());
        if (again.code !== "APPROVAL_PIN_INVALID") break;
        pin = await approvalHandler(true);
      }
    }
  }
  if (!res.ok) throw new ApiError(await toProblem(res));
  if (opts.raw) return res as unknown as T;
  if (res.status === 204) return undefined as T;
  const type = res.headers.get("content-type") ?? "";
  return (type.includes("json") ? await res.json() : await res.text()) as T;
}

export const api = {
  get: <T>(path: string, query?: RequestOptions["query"]) => request<T>(path, { query }),
  post: <T>(path: string, body?: unknown, opts: Omit<RequestOptions, "body" | "method"> = {}) =>
    request<T>(path, { ...opts, method: "POST", body }),
  put: <T>(path: string, body?: unknown, opts: Omit<RequestOptions, "body" | "method"> = {}) =>
    request<T>(path, { ...opts, method: "PUT", body }),
  patch: <T>(path: string, body?: unknown, opts: Omit<RequestOptions, "body" | "method"> = {}) =>
    request<T>(path, { ...opts, method: "PATCH", body }),
  del: <T>(path: string) => request<T>(path, { method: "DELETE" }),
};

/** GET with the ETag header, for edits that need If-Match. */
export async function getWithEtag<T>(path: string): Promise<{ data: T; etag: string }> {
  const res = await request<Response>(path, { raw: true });
  return { data: (await res.json()) as T, etag: res.headers.get("ETag") ?? "" };
}

export async function download(path: string, query: RequestOptions["query"], fallbackName: string): Promise<void> {
  const res = await request<Response>(path, { query, raw: true });
  const blob = await res.blob();
  const name = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "")?.[1] ?? fallbackName;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

/** Open an authenticated document (invoice HTML/PDF) in a new tab, so the browser can print it. */
export async function openDocument(path: string): Promise<void> {
  const win = window.open("", "_blank");
  const res = await request<Response>(path, { raw: true });
  const url = URL.createObjectURL(await res.blob());
  if (win) win.location.href = url;
  else window.location.href = url;
}
