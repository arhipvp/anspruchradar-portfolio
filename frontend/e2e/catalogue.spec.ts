import { expect, test } from "@playwright/test";
import { catalogueMessages } from "../src/lib/i18n/catalogue";
import { getMessages } from "../src/lib/i18n";

// Positive browser data belongs only to ops/verify_catalogue.py's disposable stack.
if (process.env.CATALOGUE_QA === '1') {
  for (const locale of ['de', 'en'] as const) {
    const t = catalogueMessages(locale), m = getMessages(locale);
    const companyPath = locale === 'de' ? '/de/unternehmen/mueller-beispiel/' : '/en/companies/mueller-example/';
    const casePath = `/${locale}/${locale === 'de' ? 'faelle/testfall' : 'cases/test-case'}-aktuell/`;
    if (process.env.E2E_EXPECT_DOWN === '1') {
      test(`${locale}: catalogue dependency outage stays distinct from empty results`, async ({ page, request }, testInfo) => {
        const api = await request.get(`/api/v1/companies/?locale=${locale}`);
        expect(api.status()).toBe(503);
        const error = await api.json();
        expect(error.code).toBe('SERVICE_UNAVAILABLE');
        expect(error.request_id).toMatch(/^[a-f0-9]{32}$/);
        expect(api.headers()['cache-control']).toContain('no-store');
        for (const path of [`/${locale}/?q=Mueller`, companyPath, casePath]) {
          await page.goto(path);
          await expect(page.getByTestId('service-unavailable')).toBeVisible();
          await expect(page.getByText(t.emptyCases, { exact: true })).toHaveCount(0);
          await expect(page.getByText(t.emptySearch, { exact: true })).toHaveCount(0);
          await expect(page.getByText(m.notFoundTitle, { exact: true })).toHaveCount(0);
        }
        await page.screenshot({ path: testInfo.outputPath(`${locale}-unavailable.png`), fullPage: true });
      });
      continue;
    }
    test(`${locale}: search → company → published case → sources, keyboard and locale`, async ({ page }, testInfo) => {
      const errors: string[] = [];
      page.on('pageerror', error => errors.push(error.message));
      await page.goto(`/${locale}/`);
      await expect(page.getByRole('heading', { name: t.cases, exact: true })).toBeVisible();
      await expect(page.getByText('Synthetic confirmed event', { exact: true })).toHaveCount(0);
      const input = page.getByRole('searchbox', { name: t.searchLabel });
      await input.focus();
      await page.keyboard.type('Mueller');
      await page.keyboard.press('Enter');
      await page.getByRole('link', { name: 'Müller Beispiel — Synthetic →', exact: true }).click();
      await expect(page).toHaveURL(new RegExp(companyPath + '$'));
      await expect(page.getByRole('heading', { name: 'Müller Beispiel — Synthetic', exact: true })).toBeVisible();
      await expect(page.getByText('Synthetic Tarif Alpha', { exact: false }).first()).toBeVisible();
      await page.getByRole('link', { name: locale === 'de' ? 'EN' : 'DE', exact: true }).click();
      await expect(page).toHaveURL(locale === 'de' ? /\/en\/companies\/mueller-example\/$/ : /\/de\/unternehmen\/mueller-beispiel\/$/);
      await page.getByRole('link', { name: locale.toUpperCase(), exact: true }).click();
      await expect(page.locator('html')).toHaveAttribute('lang', locale);
      await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'instant' }));
      await page.screenshot({ path: testInfo.outputPath(`${locale}-company.png`), fullPage: true });
      await page.locator(`a[href="${casePath}"]`).first().click();
      await expect(page.getByRole('heading', { name: locale === 'de' ? 'Synthetischer Testfall aktuell' : 'Synthetic test case aktuell', exact: true })).toBeVisible();
      await expect(page.locator('.case-status').getByText(t.processStates.ongoing, { exact: true })).toBeVisible();
      await expect(page.getByRole('heading', { name: t.conditions, exact: true })).toBeVisible();
      await expect(page.getByRole('heading', { name: t.sources, exact: true })).toBeVisible();
      await expect(page.locator('#sources a')).toHaveAttribute('href', 'https://example.test/evidence/');
      await expect(page.getByRole('link', { name: t.officialLink + ' ↗', exact: true })).toHaveAttribute('href', 'https://example.test/official/');
      await expect(page.getByRole('heading', { name: locale === 'de' ? 'Synthetisches bestätigtes Ereignis' : 'Synthetic confirmed event', exact: true })).toBeVisible();
      await expect(page.locator('main:visible')).not.toContainText('PRIVATE');
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      await page.evaluate(() => window.scrollTo({ top: 0, behavior: 'instant' }));
      await page.screenshot({ path: testInfo.outputPath(`${locale}-case.png`), fullPage: true });
      await page.getByRole('link', { name: locale === 'de' ? 'EN' : 'DE', exact: true }).click();
      await expect(page).toHaveURL(locale === 'de' ? /\/en\/cases\/test-case-aktuell\/$/ : /\/de\/faelle\/testfall-aktuell\/$/);
      await expect(page.locator('html')).toHaveAttribute('lang', locale === 'de' ? 'en' : 'de');
      expect(errors).toEqual([]);
    });
    test(`${locale}: true 404, no cases, empty search, overdue review and date-only deadline`, async ({ page, request }, testInfo) => {
      for (const path of [
        `/${locale}/${locale === 'de' ? 'unternehmen' : 'companies'}/hidden/`,
        `/${locale}/${locale === 'de' ? 'faelle/testfall' : 'cases/test-case'}-withdrawn/`,
        `/${locale}/${locale === 'de' ? 'faelle/testfall' : 'cases/test-case'}-missing/`,
        locale === 'de' ? '/de/companies/mueller-example/' : '/en/unternehmen/mueller-beispiel/',
      ]) expect((await request.get(path)).status()).toBe(404);
      await page.goto(`/${locale}/${locale === 'de' ? 'unternehmen/ohne-faelle' : 'companies/no-cases'}/`);
      await expect(page.getByText(t.companyEmpty, { exact: true })).toBeVisible();
      await expect(page.getByText(t.databaseLimit, { exact: true })).toBeVisible();
      await page.goto(`/${locale}/${locale === 'de' ? 'unternehmen/langer-name' : 'companies/long-name'}/`);
      await expect(page.getByRole('heading', { level: 1 })).toContainText('Synthetic Long');
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      await page.screenshot({ path: testInfo.outputPath(`${locale}-long-company.png`), fullPage: true });
      await page.goto(`/${locale}/?q=NonexistentSyntheticBrand`);
      await expect(page.getByText(t.emptySearch, { exact: true })).toBeVisible();
      await page.goto(casePath.replace('aktuell', 'veraltet'));
      await expect(page.getByText(t.staleNotice, { exact: true })).toBeVisible();
      await expect(page.getByText(t.processStates.ongoing, { exact: true })).toBeVisible();
      await expect(page.getByText(t.dateOnly, { exact: true })).toBeVisible();
      await expect(page.getByText(t.actionStates.expired, { exact: true })).toBeVisible();
      await expect(page.getByRole('link', { name: t.officialLink + ' ↗', exact: true })).toHaveCount(0);
      await expect(page.locator('#sources a')).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      await page.screenshot({ path: testInfo.outputPath(`${locale}-stale.png`), fullPage: true });
      await page.goto(casePath.replace('aktuell', 'heute'));
      const deadlineDate = await page.locator('.deadlines time').first().getAttribute('datetime');
      const today = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Berlin' }).format(new Date());
      expect(deadlineDate).toMatch(/^\d{4}-\d{2}-\d{2}$/);
      expect(deadlineDate! <= today).toBe(true);
      // A long outage/recovery suite can cross midnight after this fixture was published.
      if (deadlineDate === today) await expect(page.getByText(t.todayNotice, { exact: true })).toBeVisible();
      else await expect(page.locator('.deadlines').getByText(t.actionStates.expired, { exact: true })).toBeVisible();
      await expect(page.getByText(t.processStates.ongoing, { exact: true })).toBeVisible();
      await expect(page.getByRole('link', { name: t.officialLink + ' ↗', exact: true })).toHaveCount(0);
    });
    test(`${locale}: clean canonical share, native share, copy failure and metadata`, async ({ page }) => {
      await page.addInitScript(() => {
        Object.defineProperty(navigator, 'clipboard', { configurable: true, value: {
          writeText: async (value: string) => { document.documentElement.dataset.copied = value; },
        } });
        Object.defineProperty(navigator, 'share', { configurable: true, value: async (value: ShareData) => {
          document.documentElement.dataset.shared = value.url;
        } });
      });
      for (const path of [companyPath, casePath]) {
        await page.goto(path + '?q=private&answer=private&token=private');
        const canonical = new URL(path, process.env.E2E_BASE_URL).href;
        await expect(page.locator('link[rel=canonical]')).toHaveAttribute('href', canonical);
        await expect(page.locator('link[hreflang=de]')).toHaveCount(1);
        await expect(page.locator('link[hreflang=en]')).toHaveCount(1);
        await expect(page.locator('meta[name=robots]')).toHaveAttribute('content', /noindex/);
        await page.getByRole('button', { name: t.copy, exact: true }).click();
        await expect(page.getByRole('status')).toHaveText(t.copied);
        await expect(page.locator('html')).toHaveAttribute('data-copied', canonical);
        await page.getByRole('button', { name: t.share, exact: true }).click();
        await expect(page.locator('html')).toHaveAttribute('data-shared', canonical);
        await page.evaluate(() => Object.defineProperty(navigator, 'clipboard', { value: {
          writeText: async () => { throw new Error('Synthetic failure'); },
        } }));
        await page.getByRole('button', { name: t.copy, exact: true }).click();
        await expect(page.getByRole('status')).toHaveText(t.shareFailed);
        await expect(page.getByRole('link', { name: canonical, exact: true })).toHaveAttribute('href', canonical);
      }
    });
    test(`${locale}: entire guest path works without executing JavaScript`, async ({ browser }) => {
      const context = await browser.newContext({ javaScriptEnabled: false });
      const page = await context.newPage();
      await page.goto(`${process.env.E2E_BASE_URL}/${locale}/?q=Mueller`);
      await page.getByRole('link', { name: 'Müller Beispiel — Synthetic →', exact: true }).click();
      await page.locator(`a[href="${casePath}"]`).first().click();
      await expect(page.getByRole('heading', { name: t.conditions, exact: true })).toBeVisible();
      await expect(page.locator('#sources a')).toHaveAttribute('href', 'https://example.test/evidence/');
      await expect(page.getByText(t.dateOnly, { exact: true })).toBeVisible();
      await expect(page.getByRole('link', { name: t.directLink, exact: true })).toHaveAttribute('href', new URL(casePath, process.env.E2E_BASE_URL).href);
      await expect(page.getByRole('button', { name: t.copy, exact: true })).toHaveCount(0);
      await context.close();
    });
  }
}
