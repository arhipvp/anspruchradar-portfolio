import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { expect, test, type Page, type TestInfo } from '@playwright/test';
import { accountMessages, accountPath, radarPath } from '../src/lib/i18n/accounts';
import { privacyMessages, signalPaths } from '../src/lib/i18n/privacy';
import type { Locale } from '../src/lib/i18n';

const root = fileURLToPath(new URL('../..', import.meta.url));
const project = 'anspruchradar-accounts-qa', down = process.env.ACCOUNT_DEPENDENCY_DOWN ?? '';
type Fixture = { email: string; owner: string; saved: string };
function shell(source: string) {
  if (process.env.TRUST_QA !== '1' || process.env.DISCOVERY_QA_PROJECT !== project) throw new Error('Only own disposable trust QA');
  return execFileSync('docker', ['compose', '-p', project, '-f', 'compose.yaml', '-f', 'compose.test.yaml', 'exec', '-T', '-e', 'TRUST_QA=isolated-synthetic-only', '-e', 'NOTIFICATION_QA=isolated-synthetic-only', 'backend', 'uv', 'run', '--no-sync', 'python', 'manage.py', 'shell', '-c', source], { cwd: root, encoding: 'utf8' }).trim().split('\n').at(-1)!;
}
function fixture(locale: Locale): Fixture {
  return JSON.parse(shell(`import sys,json;sys.path.insert(0,'/app/tests');from trust_seed import fixture;print(json.dumps(fixture('trust-${Date.now()}-${locale}','${locale}')))`));
}
function service(action: 'stop' | 'start', name: 'worker' | 'valkey') {
  if (process.env.TRUST_QA !== '1' || process.env.DISCOVERY_QA_PROJECT !== project) throw new Error('Only own disposable trust QA services');
  execFileSync('docker', ['compose', '-p', project, '-f', 'compose.yaml', '-f', 'compose.test.yaml', action === 'start' ? 'up' : action, ...(action === 'start' ? ['-d', '--no-deps', '--no-recreate', '--wait', '--wait-timeout', '90'] : []), name], { cwd: root });
}
async function login(page: Page, locale: Locale, email: string) {
  const a = accountMessages(locale);
  await page.goto(accountPath(locale, 'login') + '?next=' + encodeURIComponent(radarPath(locale, 'settings')));
  await page.getByLabel(a.email, { exact: true }).fill(email);
  await page.getByLabel(a.password, { exact: true }).fill('Synthetic-password-123');
  await page.getByRole('button', { name: a.submit, exact: true }).click();
  await expect(page).toHaveURL(new RegExp(radarPath(locale, 'settings') + '$'));
}
async function reflow(page: Page, info: TestInfo, name: string) {
  const original = page.viewportSize()!;
  await page.setViewportSize({ width: 320, height: 900 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: info.outputPath(`${name}-reflow-320.png`), fullPage: true });
  await page.setViewportSize(original);
}
async function exportAndClose(page: Page, locale: Locale, info: TestInfo) {
  const proveBrokerRecovery = locale === 'de' && info.project.name === 'desktop' && !down;
  const f = fixture(locale), a = accountMessages(locale), t = privacyMessages(locale);
  await login(page, locale, f.email);
  console.log('S07_COOKIE ' + JSON.stringify({ locale, cookies: (await page.context().cookies()).filter(row => ['sessionid', 'csrftoken'].includes(row.name)).map(row => ({ name: row.name, expires: row.expires, httpOnly: row.httpOnly, secure: row.secure, sameSite: row.sameSite })) }));
  await page.getByRole('button', { name: t.export, exact: true }).click();
  await expect(page.getByText(t.reauth, { exact: true })).toBeVisible();
  await page.getByLabel(a.currentPassword, { exact: true }).fill('Synthetic-password-123');
  await page.getByRole('button', { name: a.reauthenticate, exact: true }).click();
  await expect(page.getByRole('status')).toHaveText(a.saved);
  const pending = page.waitForEvent('download');
  await page.getByRole('button', { name: t.export, exact: true }).click();
  const download = await pending, stream = await download.createReadStream();
  if (!stream) throw new Error('No complete JSON download');
  const chunks: Buffer[] = []; for await (const part of stream) chunks.push(Buffer.from(part));
  const raw = Buffer.concat(chunks).toString('utf8'), data = JSON.parse(raw);
  expect(data.schema_version).toBe(1); expect(data.account.id).toBe(f.owner);
  expect(data.saved_checks.some((row: { id: string }) => row.id === f.saved)).toBe(true);
  expect(data.companies.length).toBe(1); expect(data.notifications.length).toBe(1);
  expect(raw).not.toContain('radar-b@example.test');
  expect(/ciphertext|csrf_token|evidence_note|recovery_codes/.test(raw)).toBe(false);
  await expect(page.getByText(t.downloaded, { exact: true })).toBeVisible();
  await page.screenshot({ path: info.outputPath(`${locale}-privacy-controls.png`), fullPage: true });
  await reflow(page, info, `${locale}-privacy-controls`);
  await page.getByRole('button', { name: t.close, exact: true }).click();
  await expect(page.getByRole('checkbox', { name: t.confirm, exact: true })).toBeFocused();
  await page.getByRole('checkbox', { name: t.confirm, exact: true }).check();
  await page.screenshot({ path: info.outputPath(`${locale}-closure-confirmation.png`), fullPage: true });
  await reflow(page, info, `${locale}-closure-confirmation`);
  if (!down && info.project.name === 'desktop') {
    const path = '**/api/v1/account/close/**';
    await page.route(path, route => route.continue({ postData: JSON.stringify({ ...route.request().postDataJSON(), expected_owner_id: crypto.randomUUID() }) }));
    try {
      await page.getByRole('button', { name: t.confirmButton, exact: true }).click();
      await expect(page.getByText(t.changed, { exact: true })).toBeFocused();
      expect((await page.request.get('/api/v1/preferences/')).status()).toBe(200);
      expect(shell(`from apps.privacy.models import Closure;print(Closure.objects.filter(pk='${f.owner}').exists())`)).toBe('False');
      await page.screenshot({ path: info.outputPath(`${locale}-closure-owner-changed.png`), fullPage: true });
      await reflow(page, info, `${locale}-closure-owner-changed`);
    } finally { await page.unroute(path); }
    await page.reload();
    await page.getByRole('button', { name: t.close, exact: true }).click();
    await page.getByRole('checkbox', { name: t.confirm, exact: true }).check();
  }
  if (proveBrokerRecovery) service('stop', 'worker');
  try {
    await page.getByRole('button', { name: t.confirmButton, exact: true }).click();
    await expect(page.getByRole('heading', { name: t.closed, exact: true })).toBeVisible();
    await expect(page.getByRole('heading', { name: t.closed, exact: true })).toBeFocused();
    await expect(page.getByText(f.email, { exact: true })).toHaveCount(0);
    expect((await page.request.get('/api/v1/preferences/')).status()).toBe(401);
    if (proveBrokerRecovery) {
      service('stop', 'valkey');
      expect(shell(`from apps.privacy.models import Closure;print(Closure.objects.get(pk='${f.owner}').state)`)).toBe('pending');
    }
  } finally {
    if (proveBrokerRecovery) { service('start', 'valkey'); service('start', 'worker'); }
  }
  await expect.poll(() => shell(`from django.contrib.auth import get_user_model;print(get_user_model().objects.filter(pk='${f.owner}').exists())`), { timeout: 75000, intervals: [1000, 3000, 5000] }).toBe('False');
  expect(shell(`import json;from django.contrib.sessions.models import Session;print(any('${f.owner}' in json.dumps(s.get_decoded()) or '${f.owner.replaceAll('-', '')}' in json.dumps(s.get_decoded()) for s in Session.objects.all()))`)).toBe('False');
}

if (process.env.TRUST_QA === '1') {
  test.setTimeout(150000);
  test.beforeEach(() => { if (!down || down === 'mailpit') shell("from django.core.cache import cache;cache.clear();from redis import Redis;r=Redis.from_url('redis://valkey:6379/2');[r.delete(k) for prefix in ('private','accounts','signals','export') for k in r.scan_iter('anspruchradar:'+prefix+':v1:*')]"); });
  for (const locale of ['de', 'en'] as const) {
    const a = accountMessages(locale), t = privacyMessages(locale);
    if (down && down !== 'mailpit') {
      test(`${locale}: real ${down} signal failure retains input and private export fails closed`, async ({ page }, info) => {
        const session = process.env.NOTIFICATION_QA_SESSION;
        if (!session) throw new Error('Pre-established synthetic owner required');
        await page.context().addCookies([{ name: 'sessionid', value: session, url: process.env.E2E_BASE_URL ?? 'http://localhost:18084' }]);
        await page.goto(signalPaths[locale]);
        await page.getByLabel(t.url, { exact: true }).fill('https://example.test/outage/');
        await page.getByLabel(t.description, { exact: true }).fill('Synthetic retained report');
        await page.getByRole('button', { name: t.submit, exact: true }).click();
        await expect(page.locator('.account-form').getByRole('alert')).toContainText(a.error);
        await expect(page.getByRole('textbox', { name: t.description, exact: true })).toHaveValue('Synthetic retained report');
        const csrf = (await page.context().cookies()).find(row => row.name === 'csrftoken')?.value ?? '';
        expect((await page.request.post('/api/v1/account/export/', { data: {}, headers: { 'X-CSRFToken': csrf } })).status()).toBe(503);
        await page.screenshot({ path: info.outputPath(`${locale}-${down}-signal.png`) });
      });
      continue;
    }
    test(`${locale}: export and closure revoke access and complete through the real worker${down ? ' during SMTP failure' : ''}`, async ({ page }, info) => {
      await exportAndClose(page, locale, info);
      await page.screenshot({ path: info.outputPath(`${locale}-closed.png`) });
    });
    if (down) continue;
    test(`${locale}: signal validation, safe acceptance and no automatic publication`, async ({ page }, info) => {
      await page.goto(signalPaths[locale]);
      await expect(page.getByLabel(t.description, { exact: true })).toBeVisible();
      const lab = await page.evaluate(() => {
        const luma = (color: string) => color.match(/[\d.]+/g)!.slice(0, 3).map(Number).map(value => value / 255).map(value => value <= .04045 ? value / 12.92 : ((value + .055) / 1.055) ** 2.4).reduce((sum, value, index) => sum + value * [.2126, .7152, .0722][index], 0);
        const ratio = (a: string, b: string) => (Math.max(luma(a), luma(b)) + .05) / (Math.min(luma(a), luma(b)) + .05);
        const field = getComputedStyle(document.querySelector('textarea')!), body = getComputedStyle(document.body), lead = getComputedStyle(document.querySelector('.lead')!);
        const nav = performance.getEntriesByType('navigation')[0] as PerformanceNavigationTiming;
        return { path: location.pathname, width: innerWidth, scrollWidth: document.documentElement.scrollWidth, borderContrast: Math.min(ratio(field.borderTopColor, field.backgroundColor), ratio(field.borderTopColor, body.backgroundColor)), textContrast: ratio(field.color, field.backgroundColor), leadContrast: ratio(lead.color, body.backgroundColor), domContentLoadedMs: nav.domContentLoadedEventEnd, fcpMs: performance.getEntriesByName('first-contentful-paint')[0]?.startTime ?? null };
      });
      console.log('S07_LAB ' + JSON.stringify(lab));
      expect(lab.borderContrast).toBeGreaterThanOrEqual(3);
      expect(lab.textContrast).toBeGreaterThanOrEqual(4.5);
      expect(lab.leadContrast).toBeGreaterThanOrEqual(4.5);
      expect(lab.scrollWidth).toBeLessThanOrEqual(lab.width);
      await page.getByLabel(t.url, { exact: true }).fill('https://credentials:synthetic@example.test/source/');
      await page.keyboard.press('Tab');
      await expect(page.getByLabel(t.description, { exact: true })).toBeFocused();
      await page.getByLabel(t.description, { exact: true }).fill('<script>synthetic report</script>');
      await page.keyboard.press('Tab');
      await expect(page.getByRole('button', { name: t.submit, exact: true })).toBeFocused();
      await page.keyboard.press('Enter');
      await expect(page.locator('.account-form').getByRole('alert')).toContainText(t.invalid);
      await expect(page.getByRole('textbox', { name: t.description, exact: true })).toHaveValue('<script>synthetic report</script>');
      await page.getByLabel(t.url, { exact: true }).fill('https://example.test/source/');
      await page.getByRole('button', { name: t.submit, exact: true }).click();
      await expect(page.getByRole('status')).toHaveText(t.accepted);
      await expect(page.getByRole('status')).toBeFocused();
      expect(shell("from apps.editorial_signals.models import Signal;print(Signal.objects.filter(state='new').count()>0)")).toBe('True');
      await page.screenshot({ path: info.outputPath(`${locale}-signal-accepted.png`) });
    });
    test(`${locale}: breadcrumbs/schema/noindex and 320px reflow`, async ({ page }, info) => {
      await page.setViewportSize({ width: 320, height: 900 });
      await page.goto(locale === 'de' ? '/de/faelle/pruefung-fee/' : '/en/cases/check-fee/');
      await expect(page.locator('.breadcrumbs li')).toHaveCount(2);
      const schema = JSON.parse(await page.locator('script[type="application/ld+json"]').innerText());
      expect(schema['@graph'].map((row: { '@type': string }) => row['@type'])).toEqual(['WebPage', 'BreadcrumbList']);
      expect(await page.locator('meta[name="robots"]').getAttribute('content')).toContain('noindex');
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
      const sitemap = await page.request.get('/sitemap.xml');
      expect(sitemap.status()).toBe(200); expect(await sitemap.text()).not.toContain('<url>');
      expect((await page.request.get('/robots.txt')).status()).toBe(200);
      await page.screenshot({ path: info.outputPath(`${locale}-reflow-320.png`), fullPage: true });
    });
    test(`${locale}: actual signal quota preserves input and focuses its message`, async ({ page }, info) => {
      await page.goto(signalPaths[locale]);
      await page.request.get('/api/v1/editorial-signals/');
      const csrf = (await page.context().cookies()).find(row => row.name === 'csrftoken')!.value;
      for (let i = 0; i < 5; i++) {
        const response = await page.request.post('/api/v1/editorial-signals/', { data: { url: 'https://example.test/quota/', description: 'Synthetic quota precondition' }, headers: { 'X-CSRFToken': csrf, 'Idempotency-Key': crypto.randomUUID() } });
        expect(response.status()).toBe(202);
      }
      await page.getByLabel(t.url, { exact: true }).fill('https://example.test/quota/');
      const longText = 'Synthetic long report '.repeat(100).slice(0, 2000);
      await page.getByLabel(t.description, { exact: true }).fill(longText);
      await page.getByRole('button', { name: t.submit, exact: true }).click();
      await expect(page.locator('.account-form').getByRole('alert')).toHaveText(t.rate);
      await expect(page.locator('.account-form').getByRole('alert')).toBeFocused();
      await expect(page.getByRole('textbox', { name: t.description, exact: true })).toHaveValue(longText);
      await page.screenshot({ path: info.outputPath(`${locale}-signal-quota.png`) });
      await reflow(page, info, `${locale}-signal-quota`);
    });
  }
}
