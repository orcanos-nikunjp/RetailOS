import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { ADMIN, loginUI } from "./support";

/** Accessibility (WCAG 2.2 AA) on staff screens and customer forms: no serious or critical axe violations. */
const serious = (v: { impact?: string | null }) => v.impact === "serious" || v.impact === "critical";

for (const path of ["/login", "/register"]) {
  test(`a11y: ${path}`, async ({ page }) => {
    await page.goto(path);
    await expect(page.locator("main, form").first()).toBeVisible();
    const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag22aa"]).analyze();
    expect(r.violations.filter(serious), JSON.stringify(r.violations.filter(serious), null, 2)).toEqual([]);
  });
}

for (const path of ["/pos", "/products", "/customers", "/reports", "/settings"]) {
  test(`a11y: ${path}`, async ({ page }) => {
    await loginUI(page, ADMIN);
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await page.waitForLoadState("networkidle");
    const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag22aa"]).analyze();
    expect(r.violations.filter(serious), JSON.stringify(r.violations.filter(serious).map((v) => ({ id: v.id, nodes: v.nodes.map((n) => n.target) })), null, 2)).toEqual([]);
  });
}
