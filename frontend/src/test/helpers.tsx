import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";

export interface Route {
  method?: string;
  path: string | RegExp;
  status?: number;
  body?: unknown;
  headers?: Record<string, string>;
}

/** Minimal fetch stub: each request takes the first matching route; routes with `once` style are consumed in order. */
export function mockFetch(routes: Route[]) {
  const calls: Array<{ method: string; url: string; headers: Record<string, string>; body: unknown }> = [];
  const queue = [...routes];
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    const headers = (init?.headers ?? {}) as Record<string, string>;
    calls.push({ method, url, headers, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    const i = queue.findIndex((r) => (r.method ?? "GET") === method && (typeof r.path === "string" ? url.includes(r.path) : r.path.test(url)));
    if (i < 0) throw new TypeError(`No route for ${method} ${url}`);
    const r = queue[i]!;
    if (queue.filter((q) => q.path.toString() === r.path.toString() && (q.method ?? "GET") === method).length > 1) queue.splice(i, 1);
    const status = r.status ?? 200;
    const isProblem = status >= 400;
    return new Response(status === 204 ? null : JSON.stringify(r.body ?? {}), {
      status,
      headers: { "content-type": isProblem ? "application/problem+json" : "application/json", ...r.headers },
    });
  });
  vi.stubGlobal("fetch", fn);
  return { fn, calls };
}

export function renderWithProviders(ui: ReactElement, { route = "/" } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

export const money = (n: number) => n.toFixed(2);

/** A draft invoice shaped like the API's InvoiceOut. */
export function invoice(over: Record<string, unknown> = {}) {
  return {
    id: "inv-1",
    number: null,
    status: "DRAFT",
    customerId: null,
    customerName: null,
    cashierName: "Asha",
    interstate: false,
    billDiscount: null,
    couponCodes: [],
    offersApplied: [],
    subtotal: "0.00",
    lineDiscountTotal: "0.00",
    offerDiscountTotal: "0.00",
    billDiscountTotal: "0.00",
    discountTotal: "0.00",
    taxableTotal: "0.00",
    taxTotal: "0.00",
    roundOff: "0.00",
    grandTotal: "0.00",
    changeGiven: "0.00",
    createdAt: "2026-12-07T10:00:00Z",
    paidAt: null,
    heldAt: null,
    cancelledAt: null,
    cancelReason: null,
    lines: [],
    payments: [],
    ...over,
  };
}

export function line(over: Record<string, unknown> = {}) {
  return {
    id: "ln-1",
    variantId: "v-1",
    itemCode: "SHI-001-M-BLU",
    name: "Linen shirt",
    variantAttributes: { size: "M", colour: "Blue" },
    hsn: "6205",
    qty: "1.000",
    unitPrice: "1299.00",
    listPrice: "1299.00",
    mrp: "1499.00",
    manualDiscount: null,
    lineDiscount: "0.00",
    offerDiscount: "0.00",
    offerNames: [],
    billDiscount: "0.00",
    taxableValue: "1159.82",
    gstRate: "12.00",
    cgst: "69.59",
    sgst: "69.59",
    igst: "0.00",
    lineTotal: "1299.00",
    isGift: false,
    returnedQty: "0.000",
    ...over,
  };
}
