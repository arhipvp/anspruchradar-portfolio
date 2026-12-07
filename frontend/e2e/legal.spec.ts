import { expect, test } from '@playwright/test';
import { legalContent, legalKinds, legalPaths } from '../src/lib/legal';

for (const locale of ['de', 'en'] as const) {
  for (const kind of legalKinds) {
    test(`${locale}: ${kind} has complete SSR text, canonical, language links and 320px reflow`, async ({ page }, info) => {
      const value = legalContent(locale, kind), path = legalPaths[kind][locale];
      const response = await page.goto(path);
      expect(response?.status()).toBe(200);
      const html = await response!.text();
      expect(html).toContain(value.title);
      expect(html).toContain('Demo-Redaktion AnspruchRadar');
      await expect(page.getByRole('heading', { name: value.title, exact: true, level: 1 })).toBeVisible();
      await expect(page.locator('html')).toHaveAttribute('lang', locale);
      await expect(page.locator('link[rel="canonical"]')).toHaveAttribute('href', new URL(path, process.env.E2E_BASE_URL ?? 'http://localhost:8080').href);
      await expect(page.locator('meta[name="robots"]')).toHaveAttribute('content', 'noindex, nofollow');
      await expect(page.locator('a[hreflang="' + (locale === 'de' ? 'en' : 'de') + '"]')).toHaveAttribute('href', legalPaths[kind][locale === 'de' ? 'en' : 'de']);
      for (const section of value.sections) await expect(page.getByRole('heading', { name: section.title, exact: true, level: 2 })).toBeVisible();
      await page.screenshot({ path: info.outputPath(`${locale}-${kind}.png`), fullPage: true });
      await page.setViewportSize({ width: 320, height: 800 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      await page.screenshot({ path: info.outputPath(`${locale}-${kind}-320.png`), fullPage: true });
    });
  }
}
