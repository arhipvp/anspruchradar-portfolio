import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { expect, test, type Page } from '@playwright/test';
import type { Locale } from '../src/lib/i18n';
import { checkMessages } from '../src/lib/i18n/checks';
import { discoveryMessages, discoveryPaths } from '../src/lib/i18n/discovery';

const root = fileURLToPath(new URL('../..', import.meta.url));
const base = process.env.E2E_BASE_URL ?? 'http://localhost:18083';
const down = process.env.DISCOVERY_DEPENDENCY_DOWN ?? '';
const project = process.env.DISCOVERY_QA_PROJECT ?? 'anspruchradar-discovery-qa';
const wizard = (page: Page) => page.locator('.discovery-wizard:visible');
const heading = (page: Page) => wizard(page).getByTestId('discovery-question');
const target = (locale: Locale, suffix = 'fee') => `/${locale}/${locale === 'de' ? 'faelle' : 'cases'}/finder-${suffix}/${locale === 'de' ? 'pruefen' : 'check'}/`;
const candidate = (page: Page, locale: Locale, suffix = 'fee') => wizard(page).getByTestId('discovery-candidate').filter({ has: page.getByRole('heading', { name: (locale === 'de' ? 'Synthetischer Finderfall ' : 'Synthetic finder case ') + suffix, exact: true }) });
function allowed() { if (!['anspruchradar-discovery-qa', 'anspruchradar-accounts-qa'].includes(project) || process.env.DISCOVERY_QA_PROJECT !== project) throw new Error('Only fixed isolated discovery QA may mutate synthetic state'); }
function shell(source: string) {
  allowed();
  return execFileSync('docker', ['compose', '-p', project, '-f', 'compose.yaml', '-f', 'compose.test.yaml', 'exec', '-T', 'backend', 'uv', 'run', '--no-sync', 'python', 'manage.py', 'shell', '-c', source], { cwd: root, encoding: 'utf8' });
}
function resetCounters() {
  allowed();
  // Each browser test has independent counter state in this disposable Valkey only.
  // The separate quota scenario performs all 120 requests without resetting within it.
  const script = "local c='0';repeat local r=redis.call('SCAN',c,'MATCH',ARGV[1],'COUNT',1000);c=r[1];for _,k in ipairs(r[2]) do redis.call('DEL',k) end until c=='0';return 1";
  execFileSync('docker', ['compose', '-p', project, '-f', 'compose.yaml', '-f', 'compose.test.yaml', 'exec', '-T', 'valkey', 'valkey-cli', '-n', '2', 'EVAL', script, '0', 'anspruchradar:discovery:v1:*'], { cwd: root });
}
async function next(page: Page, locale: Locale) { await wizard(page).getByRole('button', { name: checkMessages(locale).next + ' →', exact: true }).click(); }
async function services(page: Page, locale: Locale) {
  await wizard(page).getByRole('checkbox', { name: locale === 'de' ? 'Synthetische Bankdienste' : 'Synthetic banking services', exact: true }).check(); await next(page, locale);
}
async function brand(page: Page, locale: Locale) {
  const t = discoveryMessages(locale);
  await wizard(page).getByRole('searchbox', { name: t.search, exact: true }).fill('Pruefmarke');
  await wizard(page).getByRole('button', { name: t.searchButton, exact: true }).click();
  await wizard(page).getByRole('checkbox', { name: /^Discovery Prüfmarke/ }).check(); await next(page, locale);
}
async function complete(page: Page, locale: Locale) {
  const q = checkMessages(locale);
  await services(page, locale); await brand(page, locale);
  await wizard(page).getByRole('radio', { name: q.yes, exact: true }).check(); await next(page, locale);
  await wizard(page).getByRole('radio', { name: locale === 'de' ? 'Tarif Alpha' : 'Tariff Alpha', exact: true }).check(); await next(page, locale);
  await wizard(page).getByRole('checkbox', { name: locale === 'de' ? 'Testkonto' : 'Test account', exact: true }).check(); await next(page, locale);
  await wizard(page).getByLabel(locale === 'de' ? 'Seit welchem Datum?' : 'Since which date?', { exact: true }).fill('2024-01-01'); await next(page, locale);
  for (let index = 0; index < 6; index++) {
    await expect(heading(page)).toHaveText((locale === 'de' ? 'Synthetische Zusatzfrage ' : 'Synthetic extra question ') + (index + 1) + '?');
    await wizard(page).getByRole('radio', { name: q.yes, exact: true }).check(); await next(page, locale);
  }
  await expect(wizard(page).getByTestId('discovery-results')).toBeVisible();
}

if (process.env.DISCOVERY_QA === '1') {
  test.beforeEach(() => { if (!down) resetCounters(); });
  for (const locale of ['de', 'en'] as const) {
    const t = discoveryMessages(locale), q = checkMessages(locale);
    if (down) {
      test(`${locale}: actual ${down} discovery outage is not an empty successful selection`, async ({ page }, info) => {
        await page.goto(discoveryPaths[locale]);
        if (down === 'valkey') {
          const option = wizard(page).getByRole('checkbox', { name: locale === 'de' ? 'Synthetische Bankdienste' : 'Synthetic banking services', exact: true });
          await option.check(); await next(page, locale);
          await expect(option).toBeChecked();
        }
        await expect(wizard(page).getByRole('alert')).toContainText(q.unavailable);
        await expect(wizard(page).getByTestId('discovery-results')).toHaveCount(0);
        await page.screenshot({ path: info.outputPath(`${locale}-${down}.png`), fullPage: true });
      });
      continue;
    }
    test(`${locale}: whole selected branch → candidates → confirmed transfer → case replay and edit`, async ({ page }, info) => {
      const errors: string[] = [];
      page.on('pageerror', error => errors.push(error.message));
      await page.addInitScript(() => Object.defineProperty(navigator, 'clipboard', { value: { writeText: async (url: string) => { document.documentElement.dataset.shared = url; } } }));
      await page.goto(`/${locale}/`);
      await page.getByRole('link', { name: t.homeLink + ' →', exact: true }).click();
      await expect(heading(page)).toBeFocused(); await page.keyboard.press('Tab');
      await expect(wizard(page).getByRole('searchbox', { name: t.serviceSearch, exact: true })).toBeFocused();
      await complete(page, locale);
      await expect(wizard(page).getByTestId('discovery-candidate')).toHaveCount(5);
      await expect(candidate(page, locale, 'information')).toContainText(t.informationOnly);
      await expect(candidate(page, locale, 'information')).toContainText('Synthetic Contract B');
      await expect(candidate(page, locale)).toContainText('Synthetic Contract A');
      await expect(candidate(page, locale, 'closed').getByRole('link', { name: locale === 'de' ? 'Offizielle Stelle öffnen ↗' : 'Open official website ↗', exact: true })).toHaveCount(0);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      await wizard(page).getByRole('button', { name: locale === 'de' ? 'Link kopieren' : 'Copy link', exact: true }).click();
      await expect(page.locator('html')).toHaveAttribute('data-shared', new URL(discoveryPaths[locale], base).href);
      await page.screenshot({ path: info.outputPath(`${locale}-candidates.png`), fullPage: true });
      await candidate(page, locale).getByRole('button', { name: t.startCheck, exact: true }).click();
      await expect(wizard(page).getByTestId('handoff-panel')).toBeVisible();
      await expect(wizard(page).locator('.transfer-values > div')).toHaveCount(4);
      await page.screenshot({ path: info.outputPath(`${locale}-handoff.png`), fullPage: true });
      const alternate = locale === 'de' ? 'en' : 'de';
      await page.getByRole('link', { name: alternate.toUpperCase(), exact: true }).click();
      await expect(wizard(page).getByRole('heading', { name: discoveryMessages(alternate).handoffTitle, exact: true })).toBeVisible();
      await expect(wizard(page).locator('.transfer-values')).toContainText(alternate === 'de' ? 'Tarif Alpha' : 'Tariff Alpha');
      await page.getByRole('link', { name: locale.toUpperCase(), exact: true }).click();
      await expect(wizard(page).locator('.transfer-values')).toContainText(locale === 'de' ? 'Tarif Alpha' : 'Tariff Alpha');
      await wizard(page).getByRole('button', { name: t.confirm, exact: true }).click();
      await expect(page).toHaveURL(new RegExp(target(locale) + '$'));
      await expect(page.getByRole('heading', { name: q.outcomes.preliminary_match, exact: true })).toBeVisible();
      await expect(page.getByText(t.transferred, { exact: true })).toBeVisible();
      const check = page.locator('.wizard:not(.discovery-wizard):visible');
      await check.getByRole('button', { name: q.change, exact: true }).click();
      await check.getByRole('combobox', { name: q.editQuestion, exact: true }).selectOption('product');
      await check.getByRole('radio', { name: locale === 'de' ? 'Tarif Beta' : 'Tariff Beta', exact: true }).check();
      await check.getByRole('button', { name: q.next + ' →', exact: true }).click();
      await expect(check.getByRole('heading', { name: q.outcomes.not_match, exact: true })).toBeVisible();
      await check.getByRole('link', { name: t.backResults + ' ←', exact: true }).click();
      await expect(wizard(page).getByTestId('discovery-candidate')).toHaveCount(5);
      expect(await page.evaluate(() => [localStorage.length, sessionStorage.length])).toEqual([0, 0]);
      expect(errors).toEqual([]);
    });
    test(`${locale}: unknown is broad; explicit empty and a company without profiles are explained`, async ({ page }, info) => {
      await page.goto(discoveryPaths[locale]);
      for (let index = 0; index < 3; index++) await wizard(page).getByRole('button', { name: q.unknown, exact: true }).click();
      await expect(wizard(page).getByTestId('discovery-candidate')).toHaveCount(5);
      await expect(candidate(page, locale)).toContainText(t.uncertain);
      await page.screenshot({ path: info.outputPath(`${locale}-unknown.png`), fullPage: true });
      await page.reload(); await next(page, locale);
      await expect(wizard(page).getByText(t.empty, { exact: true })).toBeVisible();
      await page.reload(); await services(page, locale);
      await wizard(page).getByRole('checkbox', { name: /^Discovery Empty/ }).check(); await next(page, locale);
      await expect(wizard(page).getByText(t.empty, { exact: true })).toBeVisible();
      await expect(heading(page)).toHaveCount(0);
    });
    test(`${locale}: option pagination, Unicode aliases and changing an earlier company prunes answers`, async ({ page }, info) => {
      await page.goto(discoveryPaths[locale]); await services(page, locale);
      // Paginate the fixed discovery fixture, independent of companies added by other QA flows.
      await wizard(page).getByRole('searchbox', { name: t.search, exact: true }).fill('Discovery');
      await wizard(page).getByRole('button', { name: t.searchButton, exact: true }).click();
      await expect(wizard(page).getByRole('checkbox')).toHaveCount(20);
      await wizard(page).getByRole('checkbox', { name: /^Discovery Empty/ }).check();
      await wizard(page).getByRole('button', { name: t.moreOptions, exact: true }).click();
      await expect(wizard(page).getByRole('checkbox')).toHaveCount(25);
      await expect(wizard(page).getByRole('checkbox', { name: /^Discovery Empty/ })).toBeChecked();
      await wizard(page).locator('.selected-options button').click();
      await wizard(page).getByRole('searchbox', { name: t.search, exact: true }).fill('Pru\u0308fmarke');
      await wizard(page).getByRole('button', { name: t.searchButton, exact: true }).click();
      await wizard(page).getByRole('checkbox', { name: /^Discovery Prüfmarke/ }).check(); await next(page, locale);
      await wizard(page).getByRole('radio', { name: q.yes, exact: true }).check(); await next(page, locale);
      await wizard(page).getByRole('button', { name: q.back, exact: true }).click();
      await wizard(page).getByRole('combobox', { name: q.editQuestion, exact: true }).selectOption('companies');
      await wizard(page).locator('.selected-options button').click();
      await wizard(page).getByRole('searchbox', { name: t.search, exact: true }).fill('Discovery Empty');
      await wizard(page).getByRole('button', { name: t.searchButton, exact: true }).click();
      await wizard(page).getByRole('checkbox', { name: /^Discovery Empty/ }).check();
      const response = page.waitForResponse(item => new URL(item.url()).pathname === '/api/v1/discovery/' && item.request().method() === 'POST');
      await next(page, locale);
      expect(Object.keys((await (await response).json()).canonical_answers).sort()).toEqual(['companies', 'services']);
      await expect(wizard(page).getByText(t.empty, { exact: true })).toBeVisible();
      await page.screenshot({ path: info.outputPath(`${locale}-empty.png`), fullPage: true });
    });
    test(`${locale}: language retains unsent selections and search; errors and cancellation retain input`, async ({ page }, info) => {
      await page.goto(discoveryPaths[locale]);
      await wizard(page).getByRole('checkbox', { name: locale === 'de' ? 'Synthetische Bankdienste' : 'Synthetic banking services', exact: true }).check();
      const other: Locale = locale === 'de' ? 'en' : 'de', ot = discoveryMessages(other);
      await page.getByRole('link', { name: other.toUpperCase(), exact: true }).click();
      await expect(wizard(page).getByRole('checkbox', { name: other === 'de' ? 'Synthetische Bankdienste' : 'Synthetic banking services', exact: true })).toBeChecked();
      await next(page, other);
      await wizard(page).getByRole('searchbox', { name: ot.search, exact: true }).fill('Pruefmarke');
      await page.getByRole('link', { name: locale.toUpperCase(), exact: true }).click();
      await expect(wizard(page).getByRole('searchbox', { name: t.search, exact: true })).toHaveValue('Pruefmarke');
      await wizard(page).getByRole('checkbox', { name: /^Discovery Prüfmarke/ }).check();
      const pattern = /\/api\/v1\/discovery\/\?locale=/;
      await page.route(pattern, route => route.request().method() === 'POST' ? route.fulfill({ status: 503, contentType: 'application/json', body: '{"code":"SERVICE_UNAVAILABLE"}' }) : route.continue());
      await next(page, locale);
      await expect(wizard(page).getByRole('alert')).toContainText(q.unavailable);
      await expect(wizard(page).getByRole('checkbox', { name: /^Discovery Prüfmarke/ })).toBeChecked();
      await page.unroute(pattern); await wizard(page).getByRole('button', { name: q.retry, exact: true }).click();
      await expect(wizard(page).getByRole('alert')).toHaveCount(0);
      let release = () => {}; const gate = new Promise<void>(resolve => { release = resolve; });
      await page.route(pattern, async route => { if (route.request().method() !== 'POST') { await route.continue(); return; } await gate; await route.fulfill({ status: 503, contentType: 'application/json', body: '{}' }).catch(() => {}); });
      await next(page, locale); await wizard(page).getByRole('button', { name: q.abort, exact: true }).click(); release();
      await expect(wizard(page).getByRole('status')).toHaveText(q.cancelled);
      await expect(wizard(page).getByRole('alert')).toHaveCount(0); await page.unroute(pattern);
      await page.screenshot({ path: info.outputPath(`${locale}-question.png`), fullPage: true });
      await next(page, locale);
      await expect(heading(page)).toHaveText(locale === 'de' ? 'Hatten Sie den Testvertrag?' : 'Did you have the test contract?');
    });
    test(`${locale}: new case publication between proposal and confirmation requires restart`, async ({ page }, info) => {
      await page.goto(discoveryPaths[locale]); await complete(page, locale);
      await candidate(page, locale, 'version').getByRole('button', { name: t.startCheck, exact: true }).click();
      await expect(wizard(page).getByTestId('handoff-panel')).toBeVisible();
      shell('from apps.cases.models import Case\nfrom apps.cases.editorial import publish_case,draft_payload,fingerprint\nfrom django.contrib.auth import get_user_model\nc=Case.objects.get(slug_en="finder-version")\nd=c.draft\nd.summary_en+=" Synthetic update."\nd.save()\npublish_case(case_id=c.pk,actor=get_user_model().objects.get(email="synthetic@example.test"),expected_fingerprint=fingerprint(draft_payload(c,d)),reason="Synthetic handoff version check")');
      await wizard(page).getByRole('button', { name: t.confirm, exact: true }).click();
      await expect(wizard(page).getByRole('alert')).toContainText(q.versionChanged);
      await expect(wizard(page).getByTestId('handoff-panel')).toHaveCount(0);
      await page.screenshot({ path: info.outputPath(`${locale}-409.png`), fullPage: true });
      await wizard(page).getByRole('button', { name: q.restart, exact: true }).click();
      await expect(heading(page)).toHaveText(locale === 'de' ? 'Welche Testdienste nutzen Sie?' : 'Which test services do you use?');
    });
    test(`${locale}: a pre-existing private check is not overwritten without an explicit choice`, async ({ page }) => {
      await page.goto(target(locale));
      const check = page.locator('.wizard:not(.discovery-wizard):visible');
      await check.getByRole('radio', { name: q.no, exact: true }).check(); await check.getByRole('button', { name: q.next + ' →', exact: true }).click();
      await expect(check.getByRole('heading', { name: q.outcomes.not_match, exact: true })).toBeVisible();
      await page.getByRole('link', { name: /^AnspruchRadar/ }).click();
      await page.getByRole('link', { name: t.homeLink + ' →', exact: true }).click(); await complete(page, locale);
      await candidate(page, locale).getByRole('button', { name: t.startCheck, exact: true }).click();
      await expect(wizard(page).getByText(t.existing, { exact: true })).toBeVisible();
      await wizard(page).getByRole('link', { name: t.continueExisting, exact: true }).click();
      await expect(check.getByRole('heading', { name: q.outcomes.not_match, exact: true })).toBeVisible();
      await check.getByRole('link', { name: t.backResults + ' ←', exact: true }).click();
      await candidate(page, locale).getByRole('button', { name: t.startCheck, exact: true }).click();
      await wizard(page).getByRole('button', { name: t.replace, exact: true }).click();
      await expect(check.getByRole('heading', { name: q.outcomes.preliminary_match, exact: true })).toBeVisible();
    });
    test(`${locale}: no-JS introduction, equivalent metadata, real 404 and unconfigured catalogue`, async ({ page, browser, request }, info) => {
      await page.goto(discoveryPaths[locale] + '?answers=private&token=private');
      await expect(page.locator('link[rel=canonical]')).toHaveAttribute('href', new URL(discoveryPaths[locale], base).href);
      await expect(page.locator('link[hreflang=de]')).toHaveAttribute('href', new URL(discoveryPaths.de, base).href);
      await expect(page.locator('link[hreflang=en]')).toHaveAttribute('href', new URL(discoveryPaths.en, base).href);
      await expect(page.locator('meta[name=robots]')).toHaveAttribute('content', /noindex/);
      expect((await request.get(locale === 'de' ? '/en/fallfinder/' : '/de/find-cases/')).status()).toBe(404);
      const context = await browser.newContext({ javaScriptEnabled: false, viewport: page.viewportSize() });
      try { const noJs = await context.newPage(); await noJs.goto(new URL(discoveryPaths[locale], base).href); await expect(noJs.getByText(t.noJs, { exact: true })).toBeVisible(); await expect(noJs.getByRole('button')).toHaveCount(0); await noJs.screenshot({ path: info.outputPath(`${locale}-no-js.png`), fullPage: true }); } finally { await context.close(); }
      const previous = shell('from apps.checks.models import DiscoveryDraft\nd=DiscoveryDraft.objects.get(pk=1)\nprint(d.current_revision_id)\nDiscoveryDraft.objects.filter(pk=1).update(current_revision=None)').trim().split(/\r?\n/).at(-1);
      try { await page.reload(); await expect(wizard(page).getByText(t.unconfigured, { exact: true })).toBeVisible(); }
      finally { shell(`from apps.checks.models import DiscoveryDraft\nDiscoveryDraft.objects.filter(pk=1).update(current_revision_id="${previous}")`); }
      await page.reload(); await expect(heading(page)).toBeVisible();
    });
  }
  if (!down) test('discovery gateway: CSRF and one actual 120/min quota shared by all three POST endpoints', async ({ request }, info) => {
    test.skip(info.project.name !== 'desktop', 'Shared ingress quota is checked once per phase');
    const initial = await (await request.get('/api/v1/discovery/')).json();
    const company = await (await request.get('/api/v1/companies/by-slug/finder-brand/?locale=en')).json();
    const item = await (await request.get('/api/v1/cases/by-slug/finder-fee/?locale=en')).json();
    const check = await (await request.get(`/api/v1/cases/${item.id}/check/`)).json();
    const body = { definition_version: initial.definition_version, answers: {} };
    expect((await request.post('/api/v1/discovery/', { data: body })).status()).toBe(403);
    const headers = { 'X-CSRFToken': initial.csrf_token };
    expect((await request.post('/api/v1/discovery/', { data: body, headers: { ...headers, Origin: 'https://foreign.example.test' } })).status()).toBe(403);
    const completeAnswers = { services: [initial.question.options[0].value], companies: [company.id], has_contract: true, product: 'alpha', benefits: ['account'], since: '2024-01-01', ...Object.fromEntries(Array.from({ length: 6 }, (_, index) => [`extra_${index}`, true])) };
    const calls = [ ['/api/v1/discovery/', body], ['/api/v1/discovery/options/', { ...body, question_id: 'services', q: '' }], ['/api/v1/discovery/handoff/', { ...body, answers: completeAnswers, case_id: item.id, case_definition_version: check.definition_version }] ] as const;
    await Promise.all(Array.from({ length: 8 }, async (_, worker) => {
      for (let index = worker; index < 120; index += 8) {
        const [path, data] = calls[index % 3];
        expect((await request.post(path, { data, headers: { ...headers, 'X-Real-IP': `192.0.2.${index+1}` } })).status()).toBe(200);
      }
    }));
    for (const [path, data] of calls) { const response = await request.post(path, { data, headers: { ...headers, 'X-Real-IP': '203.0.113.1' } }); expect(response.status()).toBe(429); expect(response.headers()['retry-after']).toBe('60'); }
  });
}
