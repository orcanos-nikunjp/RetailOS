import { expect, test } from "@playwright/test";
import { ADMIN, Api, loginUI, makeItem } from "./support";

/**
 * Journey 10: backup and restore round-trip. Runs last: restoring rewinds the shop's data to the backup.
 * A product added after the backup is gone after the restore; one added before it is still there.
 */
test("journey 10: back up, change data, restore", async ({ page, request }) => {
  const api = await Api.login(request);
  const before = await makeItem(api);

  await loginUI(page, ADMIN);
  await page.goto("/settings?tab=backups");
  await page.getByRole("button", { name: "Back up now" }).click();
  await expect(page.getByText("Backup finished")).toBeVisible({ timeout: 60_000 });
  const okRow = page.getByRole("row").filter({ hasText: "OK" }).first();
  await expect(okRow).toContainText("yes"); // verified by reading the archive back

  const after = await makeItem(api);
  await okRow.getByRole("button", { name: "Restore" }).click();
  await page.getByLabel("Type RESTORE").fill("RESTORE");
  await page.getByLabel("Your PIN").fill(ADMIN.pin);
  await page.getByRole("button", { name: "Restore", exact: true }).last().click();
  await expect(page.getByText(/Restore started/)).toBeVisible({ timeout: 60_000 });

  const fresh = await Api.login(request);
  const names = async (q: string) => (await fresh.get(`/products?q=${encodeURIComponent(q)}&include_inactive=true`)).items.length;
  expect(await names(before.name)).toBe(1);
  expect(await names(after.name)).toBe(0);
});
