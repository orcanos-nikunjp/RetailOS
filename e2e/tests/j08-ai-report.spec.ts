import { expect, test } from "@playwright/test";
import { ADMIN, API, EMPLOYEE, loginUI } from "./support";

/** Journey 8: an AI report question returns a result; an employee can't reach restricted data through AI. */
test("journey 8: AI report for the owner, not for an employee", async ({ page, request }) => {
  await loginUI(page, ADMIN);
  await page.goto("/reports");
  await page.getByLabel("Question").fill("Which department sold the most?");
  await page.getByRole("button", { name: "Ask" }).click();
  await expect(page.getByText(/^Showing:/)).toBeVisible();
  const card = page.getByRole("heading", { name: "Sales by department" }).locator("xpath=ancestor::section[1]");
  await expect(card.getByRole("columnheader").first()).toBeVisible();
  await expect(card.locator("tbody tr").first()).toBeVisible();

  await page.getByRole("button", { name: /Sign out/ }).click();
  await loginUI(page, EMPLOYEE);
  await page.goto("/reports");
  await expect(page.getByRole("heading", { name: "Reports" })).toBeVisible();
  await expect(page.getByText("Ask a question")).toHaveCount(0);

  const login = await (await request.post(`${API}/auth/login`, { data: { username: EMPLOYEE.username, password: EMPLOYEE.password } })).json();
  const r = await request.post(`${API}/reports/ai`, { data: { question: "Show cost prices of all items" }, headers: { Authorization: `Bearer ${login.accessToken}` } });
  expect(r.status()).toBe(403);
});
