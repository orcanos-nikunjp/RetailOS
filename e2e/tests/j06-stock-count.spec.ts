import { expect, test } from "@playwright/test";
import { ADMIN, Api, EMPLOYEE, loginUI, makeItem, uid } from "./support";

/** Journey 6: two people count at once, a sale happens during the count, the admin approves the variance. */
test("journey 6: stock count with two counters, a sale during the count, and approval", async ({ browser, request }) => {
  const api = await Api.login(request);
  const a = await makeItem(api, { stock: 10, size: "S" });
  const b = await makeItem(api, { stock: 10, size: "XL" });
  const name = `Shirts rack ${uid()}`;

  const adminCtx = await browser.newContext();
  const admin = await adminCtx.newPage();
  await loginUI(admin, ADMIN);
  await admin.goto("/count");
  await admin.getByLabel("Count name").fill(name);
  await admin.getByLabel("Scope").selectOption({ label: "Shirts" });
  await admin.getByRole("button", { name: "Start" }).click();
  await admin.getByRole("link", { name }).click();

  const phoneCtx = await browser.newContext({ viewport: { width: 412, height: 915 }, hasTouch: true, isMobile: true });
  const phone = await phoneCtx.newPage();
  await loginUI(phone, EMPLOYEE);
  await phone.goto("/count");
  await phone.getByRole("link", { name }).click();

  const count = async (page: typeof admin, code: string, times: number) => {
    const box = page.getByLabel("Scan barcode");
    for (let i = 0; i < times; i++) {
      await box.fill(code);
      await box.press("Enter");
    }
    await expect(page.getByTestId("pending")).toContainText("All scans sent");
  };
  await count(phone, a.barcode, 2);
  await count(admin, a.barcode, 1);
  await count(admin, b.barcode, 3);

  // A sale of B while the count is open.
  const inv = await api.post("/invoices", {});
  await api.post(`/invoices/${inv.id}/lines`, { variantId: b.variantId, qty: "1" });
  const drafted = await api.get(`/invoices/${inv.id}`);
  await api.post(`/invoices/${inv.id}:pay`, { payments: [{ mode: "CASH", amount: drafted.grandTotal }], print: false }, { "Idempotency-Key": crypto.randomUUID() });

  await admin.getByRole("tab", { name: "Differences" }).click();
  const rowA = admin.getByRole("row", { name: new RegExp(a.itemCode) });
  const rowB = admin.getByRole("row", { name: new RegExp(b.itemCode) });
  await expect(rowA).toContainText("3"); // counted by both people
  await expect(rowB).toContainText("9"); // expected now reflects the sale
  await admin.getByRole("button", { name: "Approve and adjust stock" }).click();
  await admin.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(admin.getByText("Count approved; stock adjusted.")).toBeVisible();

  expect(await api.onHand(a.variantId)).toBe(3);
  expect(await api.onHand(b.variantId)).toBe(3);
  await adminCtx.close();
  await phoneCtx.close();
});
