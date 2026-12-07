import { expect, test, type Page } from "@playwright/test";
import { ADMIN, API, Api, loginUI, mobile, runWorker, uid } from "./support";

async function register(page: Page, request: import("@playwright/test").APIRequestContext, who: { name: string; mobile: string; promotions: boolean }) {
  await page.goto("/register");
  await page.getByLabel("Mobile number").fill(who.mobile);
  await page.getByRole("button", { name: "Send code on WhatsApp" }).click();
  await expect(page.getByLabel("Code from WhatsApp")).toBeVisible();
  const otp = (await (await request.get(`${API}/__e2e/otp?mobile=${who.mobile}`)).json()).otp as string;
  await page.getByLabel("Code from WhatsApp").fill(otp);
  await page.getByLabel("Name").fill(who.name);
  if (who.promotions) await page.getByLabel(/Send me offers on WhatsApp/).check();
  await page.getByRole("button", { name: "Register" }).click();
  await expect(page.getByRole("heading", { name: `Welcome, ${who.name}!` })).toBeVisible();
}

/** Journey 7: customers self-register with OTP and consent; a promotion reaches only those who agreed. */
test("journey 7: self-registration with OTP, and promotions only to consenting customers", async ({ browser, page, request }) => {
  const yes = { name: `Meera ${uid()}`, mobile: mobile(), promotions: true };
  const no = { name: `Karan ${uid()}`, mobile: mobile(), promotions: false };
  for (const who of [yes, no]) {
    const ctx = await browser.newContext();
    await register(await ctx.newPage(), request, who);
    await ctx.close();
  }

  const api = await Api.login(request);
  const seg = await api.post("/segments", { name: `New this month ${uid()}`, rules: { inactive_days: 0 } }).catch(() => null);
  void seg;

  await loginUI(page, ADMIN);
  await page.goto("/campaigns");
  await page.getByRole("button", { name: "New campaign" }).click();
  const campaign = `Weekend offer ${uid()}`;
  await page.getByLabel("Name").fill(campaign);
  await page.getByRole("button", { name: "Next" }).click();
  await page.getByLabel("WhatsApp template").selectOption("promo_offer");
  await page.getByLabel("Brief for AI").fill("Weekend sale on kurtas");
  await page.getByRole("button", { name: "Draft with AI" }).click();
  await expect(page.locator("textarea")).toHaveValue(/Reply STOP/);
  await page.getByRole("button", { name: "Next" }).click();
  await page.getByRole("button", { name: "Schedule" }).click();
  await expect(page.getByRole("cell", { name: campaign })).toBeVisible();

  await runWorker(request);
  const find = async (m: string) => (await api.get(`/customers?q=${m}`)).items[0].id as string;
  const promos = async (customerId: string) => (await api.get(`/messages?customer_id=${customerId}`)).items.filter((x: { category: string }) => x.category === "MARKETING");
  expect(await promos(await find(yes.mobile))).toHaveLength(1);
  expect(await promos(await find(no.mobile))).toHaveLength(0);
});
