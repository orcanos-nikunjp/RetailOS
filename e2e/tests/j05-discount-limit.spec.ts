import { expect, test } from "@playwright/test";
import { Api, EMPLOYEE, loginUI, makeItem, scan } from "./support";

/** Journey 5: an employee's discount above their limit is blocked without an admin PIN. */
test("journey 5: discount above the limit needs an admin PIN", async ({ page, request }) => {
  const api = await Api.login(request);
  const item = await makeItem(api, { price: "1000" });
  await loginUI(page, EMPLOYEE);
  await page.goto("/pos");
  await scan(page, item.barcode);
  const row = page.getByRole("row", { name: new RegExp(item.name) });
  await expect(row).toContainText("₹1,000.00");

  // 30% is above the employee's 10% limit: the PIN dialog appears; cancelling leaves the price alone.
  await row.getByRole("button", { name: "Add" }).click();
  await page.getByLabel("Discount value").fill("30");
  await page.getByRole("button", { name: "Apply" }).click();
  await expect(page.getByRole("dialog", { name: "Admin approval needed" })).toBeVisible();
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByRole("alert").first()).toBeVisible();
  await expect(row.getByRole("button", { name: "Add" })).toBeVisible();

  // A wrong PIN is refused; the admin's PIN approves it.
  await row.getByRole("button", { name: "Add" }).click();
  await page.getByLabel("Discount value").fill("30");
  await page.getByRole("button", { name: "Apply" }).click();
  await page.getByLabel("Admin PIN").fill(EMPLOYEE.pin);
  await page.getByRole("button", { name: "Approve" }).click();
  await expect(page.getByText(/That PIN is not valid/)).toBeVisible();
  await page.getByLabel("Admin PIN").fill("1234");
  await page.getByRole("button", { name: "Approve" }).click();
  await expect(row).toContainText("−₹300.00");
});
