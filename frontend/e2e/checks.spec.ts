import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { expect, test, type Page } from '@playwright/test';
import { checkMessages } from '../src/lib/i18n/checks';
import type { Locale } from '../src/lib/i18n';

const root = fileURLToPath(new URL('../..', import.meta.url));
const base = process.env.E2E_BASE_URL ?? 'http://localhost:18082';
const down = process.env.CHECKS_DEPENDENCY_DOWN ?? '';
const pathFor = (locale: Locale, suffix = 'fee') => locale === 'de' ? `/de/faelle/pruefung-${suffix}/pruefen/` : `/en/cases/check-${suffix}/check/`;
const question = (page: Page) => page.locator('.wizard:visible [data-testid=question-heading]');
const next = (page: Page, locale: Locale) => page.getByRole('button', { name: checkMessages(locale).next + ' →', exact: true }).click();
async function match(page: Page, locale: Locale) {
  const t = checkMessages(locale);
  await expect(question(page)).toHaveText(locale === 'de' ? 'Hatten Sie den Testvertrag?' : 'Did you have the test contract?');
  await page.getByRole('radio', { name: t.yes, exact: true }).check(); await next(page, locale);
  await page.getByRole('radio', { name: locale === 'de' ? 'Tarif Alpha' : 'Tariff Alpha', exact: true }).check(); await next(page, locale);
  await page.getByRole('checkbox', { name: locale === 'de' ? 'Testkonto' : 'Test account', exact: true }).check(); await next(page, locale);
  await page.getByLabel(locale === 'de' ? 'Seit welchem Datum?' : 'Since which date?', { exact: true }).fill('2024-01-01'); await next(page, locale);
  await expect(page.getByRole('heading', { name: t.outcomes.preliminary_match, exact: true })).toBeVisible();
}
function advanceVersion() {
  const project = process.env.CHECKS_QA_PROJECT;
  if (!project || !['anspruchradar-checks-qa', 'anspruchradar-discovery-qa', 'anspruchradar-accounts-qa'].includes(project)) throw new Error('Only an explicitly disposable QA project may mutate a fixture');
  const source = [
    'from apps.cases.models import Case',
    'from apps.cases.editorial import publish_case, draft_payload, fingerprint',
    'from django.contrib.auth import get_user_model',
    'case = Case.objects.get(slug_en="check-version")',
    'draft = case.draft', 'draft.summary_en += " Synthetic update."', 'draft.save()',
    'publish_case(case_id=case.pk, actor=get_user_model().objects.get(email="synthetic@example.test"), expected_fingerprint=fingerprint(draft_payload(case,draft)), reason="Synthetic version conflict test")',
  ].join('\n');
  execFileSync('docker', ['compose', '-p', project, '-f', 'compose.yaml', '-f', 'compose.test.yaml', 'exec', '-T', 'backend', 'uv', 'run', '--no-sync', 'python', 'manage.py', 'shell', '-c', source], { cwd: root });
}

if (process.env.CHECKS_QA === '1') {
  for (const locale of ['de', 'en'] as const) {
    const t = checkMessages(locale);
    if (down) {
      test(`${locale}: real ${down} outage leaves no false result and retains entered answer`, async ({ page }, info) => {
        await page.goto(pathFor(locale));
        if (down === 'valkey') {
          await expect(question(page)).toBeVisible();
          await page.getByRole('radio', { name: t.yes, exact: true }).check(); await next(page, locale);
          await expect(page.locator('.wizard:visible').getByRole('alert')).toContainText(t.unavailable);
          await expect(page.getByRole('radio', { name: t.yes, exact: true })).toBeChecked();
        } else await expect(page.getByTestId('service-unavailable')).toBeVisible();
        await expect(page.locator('.wizard:visible [data-testid=check-result]')).toHaveCount(0);
        await page.screenshot({ path: info.outputPath(`${locale}-${down}.png`), fullPage: true });
      });
      continue;
    }
    test(`${locale}: matched check, optional estimate, keyboard, clean share and edit pruning`, async ({ page }, info) => {
      const errors: string[] = [];
      page.on('pageerror', error => errors.push(error.message));
      await page.addInitScript(() => Object.defineProperty(navigator, 'clipboard', { value: { writeText: async (url: string) => { document.documentElement.dataset.shared = url; } } }));
      await page.goto(pathFor(locale) + '?answer=private&token=private');
      await expect(question(page)).toBeFocused();
      await page.keyboard.press('Tab');
      await expect(page.getByRole('radio', { name: t.yes, exact: true })).toBeFocused();
      await match(page, locale);
      await expect(page.getByText(t.noEstimate, { exact: true })).toBeVisible();
      await page.getByRole('button', { name: t.estimateStart, exact: true }).click();
      await page.getByRole('radio', { name: t.no, exact: true }).check(); await next(page, locale);
      const fee = page.getByLabel(locale === 'de' ? 'Gebühr je Abrechnung in EUR?' : 'Fee per billing period in EUR?', { exact: true });
      await fee.fill('bad-number'); await next(page, locale);
      await expect(page.locator('.wizard:visible').getByRole('alert')).toContainText(t.invalid); await expect(fee).toHaveValue('bad-number');
      await fee.fill(locale === 'de' ? '2,005' : '2.005'); await next(page, locale);
      await page.getByLabel(locale === 'de' ? 'Wie viele bestätigte Abrechnungen?' : 'How many confirmed billing periods?', { exact: true }).fill('3'); await next(page, locale);
      await expect(page.getByTestId('estimate-amount')).toHaveText(/6[,.]02/);
      await expect(page.getByRole('button', { name: t.estimateStart, exact: true })).toHaveCount(0);
      await page.getByRole('button', { name: locale === 'de' ? 'Link kopieren' : 'Copy link', exact: true }).click();
      await expect(page.locator('html')).toHaveAttribute('data-shared', new URL(pathFor(locale).replace(/(?:pruefen|check)\/$/, ''), base).href);
      expect(await page.evaluate(() => ({ local: localStorage.length, session: sessionStorage.length }))).toEqual({ local: 0, session: 0 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      await page.screenshot({ path: info.outputPath(`${locale}-estimate.png`), fullPage: true });
      await page.getByRole('button', { name: t.change, exact: true }).click();
      await page.getByRole('combobox', { name: t.editQuestion, exact: true }).selectOption('count');
      const count = page.getByLabel(locale === 'de' ? 'Wie viele bestätigte Abrechnungen?' : 'How many confirmed billing periods?', { exact: true });
      await expect(count).toHaveValue('3');
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      await page.screenshot({ path: info.outputPath(`${locale}-edit.png`), fullPage: true });
      await count.fill('4'); await next(page, locale);
      await expect(page.getByTestId('estimate-amount')).toHaveText(/8[,.]02/);
      await page.getByRole('button', { name: t.change, exact: true }).click();
      await page.getByRole('radio', { name: t.no, exact: true }).check(); await next(page, locale);
      await expect(page.getByRole('heading', { name: t.outcomes.not_match, exact: true })).toBeVisible();
      await expect(page.getByTestId('estimate-amount')).toHaveCount(0);
      await page.screenshot({ path: info.outputPath(`${locale}-not-match.png`), fullPage: true });
      await page.reload();
      await expect(question(page)).toHaveText(locale === 'de' ? 'Hatten Sie den Testvertrag?' : 'Did you have the test contract?');
      await expect(page.getByRole('radio', { name: t.yes, exact: true })).not.toBeChecked();
      expect(errors).toEqual([]);
    });
    test(`${locale}: unknown, skip, changed tariff and second arithmetic method`, async ({ page }, info) => {
      await page.goto(pathFor(locale));
      await page.getByRole('button', { name: t.unknown, exact: true }).click();
      await expect(page.getByRole('heading', { name: t.outcomes.insufficient_data, exact: true })).toBeVisible();
      await expect(page.getByRole('button', { name: t.estimateStart, exact: true })).toHaveCount(0);
      await page.screenshot({ path: info.outputPath(`${locale}-unknown.png`), fullPage: true });
      await page.reload(); await match(page, locale);
      await page.getByRole('button', { name: t.estimateStart, exact: true }).click();
      await page.getByRole('button', { name: t.skip, exact: true }).click();
      await expect(page.getByText(t.noEstimate, { exact: true })).toBeVisible();
      await page.getByRole('button', { name: t.estimateStart, exact: true }).click();
      await page.getByRole('radio', { name: t.yes, exact: true }).check(); await next(page, locale);
      await expect(page.getByText(locale === 'de' ? 'Bei geändertem oder unbekanntem Tarif ist diese Methode nicht anwendbar.' : 'This method cannot be applied to a changed or unknown tariff.', { exact: true })).toBeVisible();
      await expect(page.getByTestId('estimate-amount')).toHaveCount(0);
      await page.goto(pathFor(locale, 'difference')); await match(page, locale);
      await page.getByRole('button', { name: t.estimateStart, exact: true }).click();
      await page.getByRole('radio', { name: t.no, exact: true }).check(); await next(page, locale);
      await page.getByLabel(locale === 'de' ? 'Bisheriger Preis in EUR?' : 'Previous price in EUR?', { exact: true }).fill('1'); await next(page, locale);
      await page.getByLabel(locale === 'de' ? 'Neuer Preis in EUR?' : 'New price in EUR?', { exact: true }).fill('3.005'); await next(page, locale);
      await page.getByLabel(locale === 'de' ? 'Wie viele bestätigte Abrechnungen?' : 'How many confirmed billing periods?', { exact: true }).fill('3'); await next(page, locale);
      await expect(page.getByTestId('estimate-amount')).toHaveText(/6[,.]02/);
    });
    test(`${locale}: language retains answers and unsent input, errors and cancellation retain input`, async ({ page }, info) => {
      await page.goto(pathFor(locale));
      await page.getByRole('radio', { name: t.yes, exact: true }).check(); await next(page, locale);
      await page.getByRole('radio', { name: locale === 'de' ? 'Tarif Alpha' : 'Tariff Alpha', exact: true }).check();
      const other: Locale = locale === 'de' ? 'en' : 'de', ot = checkMessages(other);
      await page.getByRole('link', { name: other.toUpperCase(), exact: true }).click();
      await expect(page.locator('html')).toHaveAttribute('lang', other);
      await expect(question(page)).toHaveText(other === 'de' ? 'Welches Testprodukt?' : 'Which test product?');
      await expect(page.getByRole('radio', { name: other === 'de' ? 'Tarif Alpha' : 'Tariff Alpha', exact: true })).toBeChecked();
      const routePattern = /\/api\/v1\/cases\/[^/]+\/check\//;
      await page.route(routePattern, route => route.request().method() === 'POST' ? route.fulfill({ status: 503, contentType: 'application/json', body: '{"code":"SERVICE_UNAVAILABLE"}' }) : route.continue());
      await next(page, other);
      await expect(page.locator('.wizard:visible').getByRole('alert')).toContainText(ot.unavailable);
      await expect(page.getByRole('radio', { name: other === 'de' ? 'Tarif Alpha' : 'Tariff Alpha', exact: true })).toBeChecked();
      await page.unroute(routePattern);
      await page.getByRole('button', { name: ot.retry, exact: true }).click();
      await expect(page.locator('.wizard:visible').getByRole('alert')).toHaveCount(0);
      let release = () => {};
      const gate = new Promise<void>(resolve => { release = resolve; });
      await page.route(routePattern, async route => {
        if (route.request().method() !== 'POST') { await route.continue(); return; }
        await gate; await route.fulfill({ status: 503, contentType: 'application/json', body: '{"code":"SERVICE_UNAVAILABLE"}' }).catch(() => {});
      });
      await next(page, other);
      await page.getByRole('button', { name: ot.abort, exact: true }).click();
      release();
      await expect(page.getByRole('status')).toHaveText(ot.cancelled);
      await expect(page.locator('.wizard:visible').getByRole('alert')).toHaveCount(0);
      await page.unroute(routePattern);
      await page.screenshot({ path: info.outputPath(`${other}-question.png`), fullPage: true });
      await next(page, other);
      await expect(question(page)).toHaveText(other === 'de' ? 'Welche Testleistungen?' : 'Which test services?');
    });
    test(`${locale}: explicit restart on new publication`, async ({ page }, info) => {
      await page.goto(pathFor(locale, 'version'));
      await expect(question(page)).toBeVisible();
      advanceVersion();
      await page.getByRole('radio', { name: t.yes, exact: true }).check(); await next(page, locale);
      await expect(page.locator('.wizard:visible').getByRole('alert')).toContainText(t.versionChanged);
      await expect(page.locator('.wizard:visible [data-testid=check-result]')).toHaveCount(0);
      await page.screenshot({ path: info.outputPath(`${locale}-409.png`), fullPage: true });
      await page.getByRole('button', { name: t.restart, exact: true }).click();
      await expect(question(page)).toHaveText(locale === 'de' ? 'Hatten Sie den Testvertrag?' : 'Did you have the test contract?');
      await expect(page.getByRole('radio', { name: t.yes, exact: true })).not.toBeChecked();
    });
    test(`${locale}: stale, closed action, no method and no-JS fallback`, async ({ page, browser, request }, info) => {
      await page.goto(pathFor(locale, 'stale')); await matchStale();
      async function matchStale() {
        await page.getByRole('radio', { name: t.yes, exact: true }).check(); await next(page, locale);
        await page.getByRole('radio', { name: locale === 'de' ? 'Tarif Alpha' : 'Tariff Alpha', exact: true }).check(); await next(page, locale);
        await page.getByRole('checkbox', { name: locale === 'de' ? 'Testkonto' : 'Test account', exact: true }).check(); await next(page, locale);
        await page.getByLabel(locale === 'de' ? 'Seit welchem Datum?' : 'Since which date?', { exact: true }).fill('2024-01-01'); await next(page, locale);
      }
      await expect(page.getByRole('heading', { name: t.outcomes.insufficient_data, exact: true })).toBeVisible();
      await expect(page.getByRole('button', { name: t.estimateStart, exact: true })).toHaveCount(0);
      await page.screenshot({ path: info.outputPath(`${locale}-stale.png`), fullPage: true });
      await page.goto(pathFor(locale, 'closed')); await match(page, locale);
      await expect(page.getByRole('link', { name: locale === 'de' ? 'Offizielle Stelle öffnen ↗' : 'Open official website ↗', exact: true })).toHaveCount(0);
      await expect(page.locator('.wizard:visible')).toContainText(locale === 'de' ? 'Laufend' : 'Ongoing');
      await page.goto(pathFor(locale, 'no-estimate')); await match(page, locale);
      await expect(page.getByRole('button', { name: t.estimateStart, exact: true })).toHaveCount(0);
      const noJs = await browser.newContext({ javaScriptEnabled: false, viewport: page.viewportSize() });
      const noJsPage = await noJs.newPage(); await noJsPage.goto(new URL(pathFor(locale), base).href);
      await expect(noJsPage.getByText(t.noJs, { exact: true })).toBeVisible();
      await expect(noJsPage.getByRole('button', { name: t.next + ' →', exact: true })).toHaveCount(0);
      await noJsPage.screenshot({ path: info.outputPath(`${locale}-no-js.png`), fullPage: true });
      await noJs.close();
      const infoPath = locale === 'de' ? '/de/faelle/testfall-aktuell/pruefen/' : '/en/cases/test-case-aktuell/check/';
      expect((await request.get(infoPath)).status()).toBe(404);
    });
  }
  if (!down) test('gateway API: anonymous CSRF, foreign origin, strict input and real 429', async ({ request }, info) => {
    test.skip(info.project.name !== 'desktop', 'One shared ingress counter scenario is sufficient');
    const detail = (await (await request.get('/api/v1/cases/by-slug/check-rate/?locale=en')).json()).id;
    const url = `/api/v1/cases/${detail}/check/?locale=en`;
    const initial = await (await request.get(url)).json();
    const data = { definition_version: initial.definition_version, mode: 'check', answers: { contract: false } };
    expect((await request.post(url, { data })).status()).toBe(403);
    expect((await request.post(url, { data, headers: { 'X-CSRFToken': initial.csrf_token, Origin: 'https://foreign.example.test' } })).status()).toBe(403);
    let limited = false, successes = 0;
    for (let index = 0; index < 121; index++) {
      const response = await request.post(url, { data, headers: { 'X-CSRFToken': initial.csrf_token, Origin: base, 'X-Real-IP': `192.0.2.${index}` } });
      if (response.status() === 429) {
        expect((await response.json()).code).toBe('RATE_LIMITED');
        expect(response.headers()['retry-after']).toBe('60'); limited = true; break;
      }
      expect(response.status()).toBe(200); successes++;
    }
    expect(successes).toBe(120); expect(limited).toBe(true);
  });
}
