import { expect, type APIRequestContext, type Page } from "@playwright/test";

export const API = "http://127.0.0.1:8000/api/v1";
export const ADMIN = { username: "admin", password: "Admin1234", pin: "1234" };
export const EMPLOYEE = { username: "asha", password: "Asha12345", pin: "5678" };

let counter = 0;
/** Unique suffix so journeys never collide on names, mobiles or coupon codes. */
export function uid(): string {
  counter += 1;
  return `${Date.now().toString(36).slice(-5)}${counter}`.toUpperCase();
}

export function mobile(): string {
  return `9${String(Date.now()).slice(-8)}${counter++ % 10}`;
}

export class Api {
  constructor(
    private readonly request: APIRequestContext,
    private readonly token: string,
  ) {}

  static async login(request: APIRequestContext, who = ADMIN): Promise<Api> {
    const r = await request.post(`${API}/auth/login`, { data: { username: who.username, password: who.password } });
    expect(r.ok(), await r.text()).toBeTruthy();
    return new Api(request, (await r.json()).accessToken);
  }

  async call<T = any>(method: "GET" | "POST" | "PUT" | "PATCH", path: string, data?: unknown, headers: Record<string, string> = {}): Promise<T> {
    const r = await this.request.fetch(`${API}${path}`, {
      method,
      data,
      headers: { Authorization: `Bearer ${this.token}`, ...headers },
    });
    expect(r.ok(), `${method} ${path}: ${r.status()} ${await r.text()}`).toBeTruthy();
    return (r.status() === 204 ? undefined : await r.json()) as T;
  }

  get<T = any>(path: string) {
    return this.call<T>("GET", path);
  }
  post<T = any>(path: string, data?: unknown, headers?: Record<string, string>) {
    return this.call<T>("POST", path, data, headers);
  }

  async onHand(variantId: string): Promise<number> {
    const rows = await this.get<Array<{ onHand: string }>>(`/stock?variant_id=${variantId}`);
    return Number(rows[0]?.onHand ?? 0);
  }

  async categoryId(code = "SHT"): Promise<string> {
    const cats = await this.get<Array<{ id: string; code: string }>>("/categories");
    return cats.find((c) => c.code === code)!.id;
  }
}

export interface MadeItem {
  productId: string;
  name: string;
  variantId: string;
  itemCode: string;
  barcode: string;
}

/** A shirt with one variant, received into stock through a goods receipt. */
export async function makeItem(api: Api, { price = "1000", stock = 10, size = "M", colour = "BLU" } = {}): Promise<MadeItem> {
  const name = `E2E Shirt ${uid()}`;
  const p = await api.post("/products", {
    categoryId: await api.categoryId(),
    name,
    brand: "E2E",
    attributes: {},
    variants: { values: { size: [size], colour: [colour] }, costPrice: "400", sellingPrice: price, mrp: price },
  });
  const v = p.variants[0];
  if (stock > 0) {
    await api.post("/goods-receipts", { lines: [{ variantId: v.id, qty: String(stock), unitCost: "400" }] }, { "Idempotency-Key": crypto.randomUUID() });
  }
  return { productId: p.id, name, variantId: v.id, itemCode: v.itemCode, barcode: v.barcodes[0]?.value ?? v.itemCode };
}

export async function loginUI(page: Page, who = ADMIN): Promise<void> {
  await page.goto("/login");
  const passwordTab = page.getByRole("tab", { name: "Password" });
  if (await passwordTab.isVisible()) await passwordTab.click();
  await page.getByLabel("Username").fill(who.username);
  await page.getByLabel("Password", { exact: true }).fill(who.password);
  await page.getByRole("button", { name: "Sign in" }).click();
  // The side menu is collapsed on phones, so wait for the first signed-in page instead.
  await expect(page).not.toHaveURL(/\/login/);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
}

export async function scan(page: Page, code: string): Promise<void> {
  const box = page.getByLabel("Scan or type barcode / item code");
  await box.fill(code);
  await box.press("Enter");
  await expect(box).toHaveValue("");
}

/** WhatsApp and AI unreachable (journey 9) or back. */
export async function internet(request: APIRequestContext, down: boolean): Promise<void> {
  expect((await request.post(`${API}/__e2e/internet?down=${down}`)).ok()).toBeTruthy();
}

/** Run the worker once; `aheadSeconds` pretends time has passed so retries are due. */
export async function runWorker(request: APIRequestContext, aheadSeconds = 0): Promise<{ sent: number; delivered: number }> {
  const r = await request.post(`${API}/__e2e/dispatch?ahead_seconds=${aheadSeconds}`);
  expect(r.ok()).toBeTruthy();
  return r.json();
}

export const money = (v: string | number) => Number(v).toFixed(2);
