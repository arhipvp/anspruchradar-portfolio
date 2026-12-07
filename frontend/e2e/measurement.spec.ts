import { expect, test, type Page } from '@playwright/test';
import type { Locale } from '../src/lib/i18n';
import { measurementMessages } from '../src/lib/i18n/measurement';
import { checkMessages } from '../src/lib/i18n/checks';
import { discoveryPaths } from '../src/lib/i18n/discovery';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const controls = (page: Page) => page.locator('.measurement-controls');
async function panel(page: Page, locale: Locale) {
  const details = controls(page);
  if (await details.getAttribute('open') === null) await details.locator('summary').click();
  await expect(details.getByRole('button', { name: measurementMessages(locale).allow, exact: true })).toBeVisible();
  await expect(details).toHaveAttribute('aria-busy', 'false');
  return details;
}
async function allow(page: Page, locale: Locale) {
  const t = measurementMessages(locale), details = await panel(page, locale);
  await details.getByRole('checkbox', { name: t.adult, exact: true }).check();
  await details.getByRole('button', { name: t.allow, exact: true }).click();
  await expect(details.getByRole('status').filter({ hasText: t.on })).toBeVisible();
}
function capture(page: Page) {
  const events: Record<string, unknown>[] = [];
  page.on('request', request => { if (request.method() === 'POST' && new URL(request.url()).pathname === '/api/v1/analytics/events/') events.push(request.postDataJSON()); });
  return events;
}
test.beforeEach(() => {
  if (process.env.MEASUREMENT_QA !== '1' || process.env.ACCOUNT_DEPENDENCY_DOWN) return;
  if (process.env.DISCOVERY_QA_PROJECT !== 'anspruchradar-accounts-qa') throw new Error('Only disposable measurement QA counters');
  // The preceding discovery quota test intentionally exhausts this same client.
  // Independent tests reset only this disposable project's counters, never the
  // production limits or counters during an individual quota scenario.
  execFileSync('docker', ['compose', '-p', 'anspruchradar-accounts-qa', '-f', 'compose.yaml', '-f', 'compose.test.yaml', 'exec', '-T', 'backend', 'uv', 'run', '--no-sync', 'python', 'manage.py', 'shell', '-c', "from redis import Redis;r=Redis.from_url('redis://valkey:6379/2');[r.delete(k) for k in r.scan_iter('anspruchradar:discovery:v1:*')]"], { cwd: fileURLToPath(new URL('../..', import.meta.url)) });
});
for (const locale of ['de', 'en'] as const) {
  const t = measurementMessages(locale), q = checkMessages(locale);
  const dependency = process.env.ACCOUNT_DEPENDENCY_DOWN ?? '';
  if (['db', 'backend', 'valkey'].includes(dependency)) {
    test(`${locale}: statistics fail closed during ${dependency} failure and local withdrawal remains usable`, async ({ page, context }) => {
      await page.goto(`/${locale}/`);
      const details = controls(page);
      await details.locator('summary').click();
      if (dependency === 'valkey') {
        await expect(details).toHaveAttribute('aria-busy', 'false');
        await details.getByRole('checkbox', { name: t.adult, exact: true }).check();
        await details.getByRole('button', { name: t.allow, exact: true }).click();
      }
      await expect(details.getByRole('alert')).toContainText(t.unavailable);
      if (dependency === 'valkey') await expect(details.getByRole('checkbox', { name: t.adult, exact: true })).toBeChecked();
      await details.getByRole('button', { name: t.deny, exact: true }).click();
      if (dependency === 'valkey') {
        await expect(details.getByRole('button', { name: t.deny, exact: true })).toBeEnabled();
        await expect(details).toContainText(t.off);
      } else await expect(details).toContainText(t.pending);
      expect((await context.cookies()).some(cookie => cookie.name === 'ar_analytics')).toBe(false);
      expect((await context.cookies()).find(cookie => cookie.name === 'ar_measurement_denied')?.value).toBe('1');
    });
    continue;
  }
  test(`${locale}: optional statistics, confirmed withdrawal, keyboard and 320px reflow`, async ({ page, context }, info) => {
    const events = capture(page);
    await page.goto(`/${locale}/`);
    expect((await context.cookies()).some(cookie => cookie.name === 'ar_analytics')).toBe(false);
    const details = await panel(page, locale);
    await expect(details).toContainText(t.off);
    await details.getByRole('button', { name: t.deny, exact: true }).click();
    await expect(details.getByRole('button', { name: t.deny, exact: true })).toBeEnabled();
    await expect(page.getByRole('main')).toBeVisible();
    await allow(page, locale);
    const cookie = (await context.cookies()).find(cookie => cookie.name === 'ar_analytics');
    expect(cookie?.httpOnly).toBe(true); expect(cookie?.sameSite).toBe('Lax');
    await details.getByRole('button', { name: t.revoke, exact: true }).focus();
    const confirmation = page.waitForResponse(response => new URL(response.url()).pathname === '/api/v1/analytics/consent/' && response.request().method() === 'PUT' && response.request().postDataJSON().allowed === false);
    await page.keyboard.press('Enter');
    expect((await confirmation).status()).toBe(200);
    await expect(details.getByRole('button', { name: t.deny, exact: true })).toBeEnabled();
    await expect(details.getByRole('status').filter({ hasText: t.off })).toBeVisible();
    expect((await context.cookies()).some(value => value.name === 'ar_analytics')).toBe(false);
    await page.screenshot({ path: info.outputPath(`${locale}-measurement.png`), fullPage: true });
    await page.setViewportSize({ width: 320, height: 800 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    expect(await page.evaluate(() => ({ local: localStorage.length, session: sessionStorage.length }))).toEqual({ local: 0, session: 0 });
    expect(events).toEqual([]);
    await page.screenshot({ path: info.outputPath(`${locale}-measurement-320.png`), fullPage: true });
  });
  if (process.env.MEASUREMENT_QA === '1') {
    test(`${locale}: permission midway excludes current check and a restarted check has one complete funnel`, async ({ page }, info) => {
      const events = capture(page);
      await page.goto(locale === 'de' ? '/de/faelle/pruefung-fee/pruefen/' : '/en/cases/check-fee/check/');
      const wizard = page.locator('.wizard:visible');
      await wizard.getByRole('radio', { name: q.no, exact: true }).check();
      await allow(page, locale);
      await wizard.getByRole('button', { name: q.next + ' →', exact: true }).click();
      await expect(wizard.getByTestId('check-result')).toBeVisible();
      expect(events).toEqual([]);
      // Reload is a new operation. Editing the completed result is the same
      // operation and must not retroactively acquire permission.
      await page.reload();
      await wizard.getByRole('radio', { name: q.no, exact: true }).check();
      await wizard.getByRole('button', { name: q.next + ' →', exact: true }).click();
      await expect(wizard.getByTestId('check-result')).toBeVisible();
      await expect.poll(() => events.map(event => event.name)).toEqual(['scenario_open', 'action_start', 'result_success']);
      for (const event of events) expect(Object.keys(event).sort()).toEqual(['context', 'event_id', 'flow_id', 'grant', 'locale', 'name', 'revision', 'scenario']);
      expect(new Set(events.map(event => event.flow_id)).size).toBe(1);
      await page.screenshot({ path: info.outputPath(`${locale}-measured-result.png`), fullPage: true });
    });
    test(`${locale}: discovery counts the displayed completed result once`, async ({ page }) => {
      const events = capture(page);
      await page.goto(`/${locale}/`); await allow(page, locale);
      await page.goto(discoveryPaths[locale]);
      const wizard = page.locator('.discovery-wizard:visible');
      for (let index = 0; index < 20; index++) {
        if (await wizard.getByTestId('discovery-results').isVisible()) break;
        // Different cases may legitimately ask identically worded questions.
        // The fieldset's accessible help relation identifies the active question.
        const previous = await wizard.locator('fieldset').getAttribute('aria-describedby');
        await wizard.getByRole('button', { name: q.unknown, exact: true }).click();
        // Inspect both branches atomically: otherwise the result can replace
        // the fieldset between two awaited locator calls and leave the test
        // waiting for a question that has already completed successfully.
        await expect.poll(() => wizard.evaluate((root, before) => root.querySelector('[data-testid="discovery-results"]') ? 'results' : root.querySelector('fieldset')?.getAttribute('aria-describedby') ?? before, previous)).not.toBe(previous);
      }
      await expect(wizard.getByTestId('discovery-results')).toBeVisible();
      await expect.poll(() => events.map(event => event.name)).toEqual(['scenario_open', 'action_start', 'result_success']);
      expect(events.every(event => event.scenario === 'case-discovery')).toBe(true);
    });
  }
}
