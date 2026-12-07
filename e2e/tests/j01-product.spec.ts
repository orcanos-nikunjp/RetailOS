import { expect, test } from "@playwright/test";
import { ADMIN, Api, loginUI, uid } from "./support";

/** Journey 1: add a product with variants and photos, get the AI description (faked), print labels. */
test("journey 1: new product with variants, photo, AI description and labels", async ({ page, request }) => {
  await loginUI(page, ADMIN);
  await page.goto("/products/new");
  const name = `Linen Shirt ${uid()}`;
  await page.getByLabel("Category").selectOption({ label: "— Shirts" });
  await page.getByLabel("Name", { exact: true }).fill(name);
  await page.getByLabel("Brand").fill("E2E");
  const sizes = page.getByRole("group", { name: "Size" });
  await sizes.getByRole("button", { name: "M", exact: true }).click();
  await sizes.getByRole("button", { name: "L", exact: true }).click();
  await page.getByRole("group", { name: "Colour" }).getByRole("button").first().click();
  await expect(page.getByText("Variants (2 will be created)")).toBeVisible();
  await page.getByLabel("Cost price").fill("450");
  await page.getByLabel("Selling price").fill("1299");
  await page.getByLabel("MRP").fill("1499");
  await page.getByRole("button", { name: "Create" }).click();

  await expect(page.getByRole("heading", { level: 1 })).toContainText(name);
  await expect(page.locator("tbody tr")).toHaveCount(2);

  // A photo taken on the phone: draw one in the browser and upload it.
  const jpeg = await page.evaluate(() => {
    const c = document.createElement("canvas");
    c.width = 320;
    c.height = 240;
    const g = c.getContext("2d")!;
    g.fillStyle = "#1e40af";
    g.fillRect(0, 0, 320, 240);
    return c.toDataURL("image/jpeg").split(",")[1]!;
  });
  await page.locator('input[type="file"]').setInputFiles({ name: "front.jpg", mimeType: "image/jpeg", buffer: Buffer.from(jpeg, "base64") });
  await expect(page.getByText("Photo added")).toBeVisible();
  await expect(page.getByText("Photos (1/8)")).toBeVisible();

  await page.getByRole("button", { name: "Suggest description with AI" }).click();
  await expect(page.getByText("AI suggestion — check it before saving.")).toBeVisible();
  await page.getByRole("button", { name: "Use description" }).click();
  await expect(page.getByLabel("Description")).toHaveValue(/Breathable linen-look shirt/);
  await page.getByRole("button", { name: "Save", exact: true }).first().click();
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Print labels" }).click();
  await expect(page.getByText("Labels sent to the printer")).toBeVisible();

  const api = await Api.login(request);
  const list = await api.get(`/products?q=${encodeURIComponent(name)}`);
  const product = await api.get(`/products/${list.items[0].id}`);
  expect(product.variants).toHaveLength(2);
  expect(product.images).toHaveLength(1);
  expect(product.description).toContain("Breathable");
});
