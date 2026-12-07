import { expect, test } from "@playwright/test";
import { getMessages } from "../src/lib/i18n";
import { catalogueMessages } from "../src/lib/i18n/catalogue";

for (const locale of ["de", "en"] as const) {
  const t = getMessages(locale);
  test(`${locale}: real SSR, accessible navigation and backend state`, async ({ page, request }, testInfo) => {
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
    const response = await request.get(`/${locale}/`);
    expect(response.status()).toBe(200);
    const html = await response.text();
    expect(html).toContain(t.headline);
    expect(response.headers()["x-robots-tag"]).toContain("noindex");
    await page.goto(`/${locale}/`);
    await expect(page.locator("html")).toHaveAttribute("lang", locale);
    await expect(page.getByRole("heading", { name: t.headline, level: 1 })).toBeVisible();
    await expect(page.getByTestId("service-unavailable")).toHaveCount(process.env.E2E_EXPECT_DOWN === "1" ? 1 : 0);
    if (process.env.CATALOGUE_EMPTY === '1') await expect(page.getByText(catalogueMessages(locale).emptyCases, { exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.keyboard.press("Tab");
    await expect(page.getByRole("link", { name: t.skip })).toBeFocused();
    await page.keyboard.press("Enter");
    expect(new URL(page.url()).hash).toBe("#content");
    await expect(page.locator("#content")).toBeFocused();
    await page.getByRole("link", { name: t.approachLink }).click();
    expect(new URL(page.url()).hash).toBe("#approach");
    await page.evaluate(() => window.scrollTo({ top: 0, behavior: "instant" }));
    await expect(page.getByRole("link", { name: t.skip })).not.toBeInViewport();
    await page.screenshot({ path: testInfo.outputPath(`${locale}.png`), fullPage: true });
    const other = locale === "de" ? "EN" : "DE";
    await page.getByRole("link", { name: other, exact: true }).click();
    await expect(page.locator("html")).toHaveAttribute("lang", locale === "de" ? "en" : "de");
    await expect(page.getByRole("heading", { name: getMessages(locale === "de" ? "en" : "de").headline, level: 1 })).toBeVisible();
    expect(errors).toEqual([]);
  });
  test(`${locale}: unknown page has actual 404 and translated recovery`, async ({ page }) => {
    const response = await page.goto(`/${locale}/does-not-exist/`);
    expect(response?.status()).toBe(404);
    await expect(page.getByRole("heading", { name: t.notFoundTitle })).toBeVisible();
    await page.getByRole("link", { name: t.backHome }).click();
    await expect(page.getByRole("heading", { name: t.headline, level: 1 })).toBeVisible();
  });
}
test("root redirects to German; unsupported locale is not a successful page", async ({ request }) => {
  const root = await request.get("/", { maxRedirects: 0 });
  expect(root.status()).toBe(307);
  expect(root.headers().location).toBe("/de/");
  expect((await request.get("/fr/")).status()).toBe(404);
});
