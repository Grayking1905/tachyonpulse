import { expect, test, type Page } from "@playwright/test";

const PAGES = ["/overview", "/monitor", "/live", "/async", "/threads", "/alerts", "/diff", "/folded",
  "/snapshots", "/hung", "/reports", "/settings"];

/** Collect uncaught errors and console errors, so a page that renders but throws still fails. */
function watchErrors(page: Page) {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
  page.on("console", (m) => { if (m.type() === "error") errors.push(`console: ${m.text()}`); });
  return errors;
}

test("every page loads without errors, also on reload", async ({ page }) => {
  const errors = watchErrors(page);
  for (const path of PAGES) {
    await page.goto(path);
    await expect(page.locator("#root")).not.toBeEmpty();
    await expect(page.getByText("Page not found")).toHaveCount(0);
  }
  expect(errors).toEqual([]);
});

test("styles are applied", async ({ page }) => {
  await page.goto("/overview");
  // A stylesheet that fails to load or parse leaves the browser defaults: serif font, block layout.
  await expect(page.getByRole("button", { name: "New session" })).toBeVisible();
  const look = await page.evaluate(() => ({
    font: getComputedStyle(document.body).fontFamily,
    layout: getComputedStyle(document.querySelector("#root > *")!).display,
  }));
  expect(look.font).not.toMatch(/Times/i);
  expect(["grid", "flex"]).toContain(look.layout);
});

test("a demo session streams a flame graph, and its windows show up in Differential", async ({ page }) => {
  const errors = watchErrors(page);
  await page.goto("/overview");
  await page.getByRole("button", { name: "New session" }).click();
  await page.getByRole("button", { name: "Synthetic demo" }).click();
  await page.getByRole("button", { name: "Start demo session" }).click();

  await expect(page).toHaveURL(/\/live/);
  const bars = page.locator("svg rect");
  await expect.poll(() => bars.count(), { timeout: 20_000 }).toBeGreaterThan(3);

  await page.getByRole("button", { name: "Stop session" }).click();
  await expect(page.getByRole("button", { name: "New session" })).toBeEnabled({ timeout: 20_000 });

  // Whole-session flame graph: merge the stored windows and open the result.
  await page.goto("/snapshots");
  await page.locator("table.data tbody tr").first().click();
  await page.getByRole("button", { name: "Whole session flame graph" }).click();
  await expect(page).toHaveURL(/\/live/);
  await expect.poll(() => page.locator("svg rect").count(), { timeout: 10_000 }).toBeGreaterThan(3);

  await page.goto("/diff");
  const source = page.getByRole("combobox", { name: "Baseline source" });
  await expect.poll(() => source.locator("option").count()).toBeGreaterThan(1);
  await source.selectOption({ index: 1 });
  const profiles = page.getByRole("combobox", { name: "Baseline profile" });
  await expect.poll(() => profiles.locator("option").count(), { timeout: 10_000 }).toBeGreaterThan(1);
  expect(errors).toEqual([]);
});

test("unknown API paths stay JSON errors", async ({ request }) => {
  const r = await request.get("/api/no-such-route");
  expect(r.status()).toBe(404);
  expect((await r.json()).error.code).toBe("NOT_FOUND");
});
