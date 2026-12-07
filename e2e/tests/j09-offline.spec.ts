import { expect, test } from "@playwright/test";
import { ADMIN, Api, internet, loginUI, makeItem, mobile, runWorker, scan, uid } from "./support";

/**
 * Journey 9: billing works with the internet down. The shop server is on the local network, so only internet
 * services fail: WhatsApp and AI. The bill completes, prints, and the WhatsApp invoice waits in the queue
 * until the internet is back.
 */
test("journey 9: billing works with the internet disconnected", async ({ page, request }) => {
  const api = await Api.login(request);
  const item = await makeItem(api, { price: "799" });
  const customer = await api.post("/customers", { name: `Divya ${uid()}`, mobile: mobile(), consentInvoiceWhatsapp: true });

  await loginUI(page, ADMIN);
  await internet(request, true);
  // Anything the browser tries to fetch from the internet fails too.
  await page.route(/^https?:\/\/(?!localhost|127\.0\.0\.1)/, (route) => route.abort("internetdisconnected"));
  try {
    await page.goto("/pos");
    await scan(page, item.barcode);
    await page.keyboard.press("F4");
    await page.getByLabel("Search customers").fill(customer.mobile.slice(-10));
    await page.getByRole("button", { name: new RegExp(customer.name) }).click();
    await expect(page.getByRole("button", { name: "Change (F4)" })).toBeVisible();
    await page.keyboard.press("F12");
    await page.getByRole("button", { name: "Confirm payment" }).click();
    const number = (await page.getByTestId("invoice-number").innerText()).trim();
    expect(number).not.toBe("");
    await expect(page.getByText("Printed")).toBeVisible();
    await expect(page.getByText("WhatsApp: queued")).toBeVisible();

    const inv = (await api.get(`/invoices?status=PAID&q=${encodeURIComponent(number)}`)).items[0];
    // The worker tries while offline: nothing is lost, the message is retried later.
    await runWorker(request);
    const waiting = (await api.get(`/messages?ref_id=${inv.id}`)).items[0];
    expect(waiting.status).toBe("QUEUED");
    expect(waiting.attempts).toBe(1);

    // AI features fail politely; billing is not affected.
    await page.goto(`/products/${item.productId}`);
    await expect(page.getByRole("heading", { level: 1 })).toContainText(item.name);

    await internet(request, false);
    await runWorker(request, 120); // after the retry back-off
    const sent = (await api.get(`/messages?ref_id=${inv.id}`)).items[0];
    expect(["SENT", "DELIVERED"]).toContain(sent.status);
  } finally {
    await internet(request, false);
  }
});
