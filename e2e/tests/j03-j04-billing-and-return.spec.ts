import { expect, test } from "@playwright/test";
import { ADMIN, Api, type MadeItem, loginUI, makeItem, mobile, money, scan, uid } from "./support";

test.describe.serial("billing and return", () => {
  let shirt: MadeItem;
  let tee: MadeItem;
  let invoiceNumber = "";
  let invoiceId = "";
  const couponPrefix = `E2E${uid()}`;
  let couponCode = "";
  const customer = { name: `Ravi ${uid()}`, mobile: mobile() };

  test.beforeAll(async ({ request }) => {
    const api = await Api.login(request);
    shirt = await makeItem(api, { price: "1000", stock: 10, size: "M" });
    tee = await makeItem(api, { price: "500", stock: 10, size: "L", colour: "BLK" });
    // An automatic offer on the shirt and a coupon offer on the whole bill; both may combine.
    await api.post("/offers", { name: `Shirt 10% ${uid()}`, type: "PERCENT", rules: { percent: "10" }, scope: { kind: "items", ids: [shirt.productId] }, stackable: true });
    const couponOffer = await api.post("/offers", {
      name: `Coupon ₹100 ${uid()}`,
      type: "SPEND_X_GET_Y",
      rules: { min_spend: "1000", amount: "100" },
      requiresCoupon: true,
      stackable: true,
    });
    const codes = await api.post(`/offers/${couponOffer.id}/coupons:generate`, { count: 1, prefix: couponPrefix, maxUses: 1 });
    couponCode = codes[0].code;
    await api.post("/customers", { name: customer.name, mobile: customer.mobile, consentInvoiceWhatsapp: true });
  });

  /** Journey 3: 5 items, line discount, automatic offer, coupon, split payment, GST right, stock down, WhatsApp queued. */
  test("journey 3: bill five items with discounts, offer, coupon and split payment", async ({ page, request }) => {
    const api = await Api.login(request);
    await loginUI(page, ADMIN);
    await page.goto("/pos");
    for (const code of [shirt.barcode, shirt.barcode, shirt.barcode, tee.barcode, tee.barcode]) await scan(page, code);
    await expect(page.getByText(shirt.name)).toBeVisible();
    await expect(page.getByText(tee.name)).toBeVisible();

    // Line discount of 5% on the T-shirt line.
    await page.getByRole("row", { name: new RegExp(tee.name) }).getByRole("button", { name: "Add" }).click();
    await page.getByLabel("Discount value").fill("5");
    await page.getByRole("button", { name: "Apply" }).click();
    await expect(page.getByRole("row", { name: new RegExp(tee.name) })).toContainText("−₹50.00");

    // Customer (F4) and coupon (F8).
    await page.keyboard.press("F4");
    await page.getByLabel("Search customers").fill(customer.mobile);
    await page.getByRole("button", { name: new RegExp(customer.name) }).click();
    await expect(page.getByRole("button", { name: "Change (F4)" })).toBeVisible();
    await page.keyboard.press("F8");
    await page.getByLabel("Coupon codes").fill(couponCode);
    await page.getByRole("button", { name: "Apply" }).click();
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expect(page.getByText(/^Coupon ₹100 .*: −₹100\.00$/)).toBeVisible();

    const total = (await page.getByTestId("grand-total").innerText()).replace(/[₹,]/g, "");
    // Split: ₹500 cash, the rest by UPI.
    await page.keyboard.press("F12");
    await page.getByLabel("Payment 1 amount").fill("500");
    await page.getByRole("button", { name: "+ Split payment" }).click();
    await expect(page.getByLabel("Payment 2 amount")).toHaveValue(money(Number(total) - 500));
    await page.getByLabel("Payment 2 reference").fill("UPI-E2E-1");
    await page.getByRole("button", { name: "Confirm payment" }).click();

    invoiceNumber = (await page.getByTestId("invoice-number").innerText()).trim();
    expect(invoiceNumber).not.toBe("");
    await expect(page.getByText("WhatsApp: queued")).toBeVisible();

    const found = await api.get(`/invoices?status=PAID&q=${encodeURIComponent(invoiceNumber)}`);
    invoiceId = found.items[0].id;
    const inv = await api.get(`/invoices/${invoiceId}`);
    expect(Number(inv.lineDiscountTotal)).toBeCloseTo(50, 2);
    expect(Number(inv.offerDiscountTotal)).toBeGreaterThan(0); // 10% on shirts + ₹100 coupon
    const sum = (k: string) => inv.lines.reduce((a: number, l: Record<string, string>) => a + Number(l[k]), 0);
    // GST: tax total equals the line taxes; taxable + tax + round-off equals the grand total.
    expect(money(sum("cgst") + sum("sgst") + sum("igst"))).toBe(money(inv.taxTotal));
    expect(money(Number(inv.taxableTotal) + Number(inv.taxTotal) + Number(inv.roundOff))).toBe(money(inv.grandTotal));
    expect(inv.payments.map((p: { mode: string }) => p.mode).sort()).toEqual(["CASH", "UPI"]);
    expect(await api.onHand(shirt.variantId)).toBe(7);
    expect(await api.onHand(tee.variantId)).toBe(8);
    const msgs = await api.get(`/messages?ref_id=${invoiceId}`);
    expect(msgs.items.map((m: { status: string }) => m.status)).toContain("QUEUED");
  });

  /** Journey 4: return one item against that invoice; credit note; stock restored. */
  test("journey 4: return one item and issue a credit note", async ({ page, request }) => {
    const api = await Api.login(request);
    await loginUI(page, ADMIN);
    await page.goto("/returns");
    await page.getByLabel("Invoice number or customer").fill(invoiceNumber);
    await page.getByRole("button", { name: "Find bill" }).click();
    await page.getByRole("button", { name: new RegExp(invoiceNumber) }).click();
    await page.getByLabel(`Return quantity for ${tee.name}`).fill("1");
    await page.getByPlaceholder("e.g. Size does not fit").fill("Size does not fit");
    await page.getByRole("button", { name: "Create credit note" }).click();
    await expect(page.getByText("Credit note created")).toBeVisible();
    expect(await api.onHand(tee.variantId)).toBe(9);
    const inv = await api.get(`/invoices/${invoiceId}`);
    const line = inv.lines.find((l: { variantId: string }) => l.variantId === tee.variantId);
    expect(Number(line.returnedQty)).toBe(1);
  });
});
