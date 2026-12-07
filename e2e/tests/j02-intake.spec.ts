import { expect, test } from "@playwright/test";
import { ADMIN, Api, loginUI, makeItem } from "./support";

/** Journey 2: receive stock by scanning on a phone; stock goes up. @mobile */
test("journey 2: receive stock by scanning on a phone @mobile", async ({ page, request }) => {
  const api = await Api.login(request);
  const item = await makeItem(api, { stock: 0 });
  expect(await api.onHand(item.variantId)).toBe(0);

  await loginUI(page, ADMIN);
  await page.goto("/intake");
  const box = page.getByLabel("Scan barcode");
  for (let i = 0; i < 3; i++) {
    await box.fill(item.barcode);
    await box.press("Enter");
    await expect(box).toHaveValue("");
  }
  await expect(page.getByLabel(`Quantity of ${item.itemCode}`)).toHaveValue("3");
  await page.getByRole("button", { name: "Save receipt" }).click();
  await expect(page.getByText(/Receipt #\d+ saved/)).toBeVisible();

  expect(await api.onHand(item.variantId)).toBe(3);
});
