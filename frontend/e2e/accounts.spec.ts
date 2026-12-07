import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { expect, test, type Page, type BrowserContext } from '@playwright/test';
import { accountMessages, accountPath, radarPath } from '../src/lib/i18n/accounts';
import { checkMessages } from '../src/lib/i18n/checks';
import type { Locale } from '../src/lib/i18n';

const root = fileURLToPath(new URL('../..', import.meta.url));
const project = 'anspruchradar-accounts-qa', down = process.env.ACCOUNT_DEPENDENCY_DOWN ?? '';
const password = 'Synthetic-password-123', handoff = 'anspruchradar:save:v1';
function shell(source: string) {
  if (process.env.DISCOVERY_QA_PROJECT !== project) throw new Error('Only the disposable accounts project may mutate synthetic state');
  return execFileSync('docker', ['compose', '-p', project, '-f', 'compose.yaml', '-f', 'compose.test.yaml', 'exec', '-T', 'backend', 'uv', 'run', '--no-sync', 'python', 'manage.py', 'shell', '-c', source], { cwd: root, encoding: 'utf8' });
}
function reset() {
  shell("from django.core.cache import cache;cache.clear();from redis import Redis;r=Redis.from_url('redis://valkey:6379/2');[r.delete(k) for k in r.scan_iter('anspruchradar:private:v1:*')];[r.delete(k) for k in r.scan_iter('anspruchradar:accounts:v1:*')]");
}
async function login(page: Page, locale: Locale, email = 'radar-a@example.test', next = radarPath(locale), pass = password) {
  const t = accountMessages(locale);
  await page.goto(accountPath(locale, 'login') + '?next=' + encodeURIComponent(next));
  await page.getByLabel(t.email, { exact: true }).fill(email);
  await page.getByLabel(t.password, { exact: true }).fill(pass);
  // Wait for authentication before starting the separate navigation assertion.
  // The gateway allows 3s to connect and 10s to receive an auth response.
  const [response] = await Promise.all([
    page.waitForResponse(reply => new URL(reply.url()).pathname === '/_allauth/browser/v1/auth/login' && reply.request().method() === 'POST', { timeout: 15000 }),
    page.getByRole('button', { name: t.submit, exact: true }).click(),
  ]);
  expect(response.status()).toBe(200);
  await expect(page).toHaveURL(new RegExp(next.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '$'));
}
async function api(context: BrowserContext, path: string, method = 'GET', data?: unknown, headers: Record<string, string> = {}) {
  const csrf = (await context.cookies()).find(row => row.name === 'csrftoken')?.value ?? '';
  return context.request.fetch(path, { method, ...(data === undefined ? {} : { data }), headers: { 'X-CSRFToken': csrf, ...headers } });
}
async function mailLink(email: string, suffix = 'verify') {
  const source = `import json,re,urllib.request; m=json.load(urllib.request.urlopen('http://mailpit:8025/api/v1/messages')); matches=[x for x in m['messages'] if any(t['Address']=='${email}' for t in x['To'])]; bodies=[json.load(urllib.request.urlopen('http://mailpit:8025/api/v1/message/'+x['ID']))['Text'] for x in matches]; links=[u for b in bodies for u in re.findall(r'http://[^\\s<>]+',b) if '#key=' in u]; print(next(u for u in links if '${suffix}' in u))`;
  let link = '';
  await expect.poll(() => { try { link = shell(source).trim().split('\n').at(-1)!; return link.includes('#key='); } catch { return false; } }, { timeout: 15000 }).toBe(true);
  return link;
}
async function guestDraft(page: Page, locale: Locale) {
  const q = checkMessages(locale);
  await page.goto(locale === 'de' ? '/de/faelle/pruefung-fee/pruefen/' : '/en/cases/check-fee/check/');
  await page.getByRole('radio', { name: q.yes, exact: true }).check();
  await page.getByRole('button', { name: q.next + ' →', exact: true }).click();
  await expect(page.getByTestId('question-heading')).toHaveText(locale === 'de' ? 'Welches Testprodukt?' : 'Which test product?');
}
async function saveDraft(page: Page, locale: Locale) {
  const t = accountMessages(locale);
  await guestDraft(page, locale);
  await page.getByRole('button', { name: t.save, exact: true }).click();
  await expect(page.getByTestId('save-confirmation')).toBeVisible();
  await page.getByRole('button', { name: t.confirmSave, exact: true }).click();
  await expect(page.locator('.saved-record')).toBeVisible();
  return page.url().split('/').filter(Boolean).at(-1)!;
}

if (process.env.ACCOUNT_QA === '1') {
  test.setTimeout(60000);
  test.beforeEach(() => { if (!down) reset(); });
  for (const locale of ['de', 'en'] as const) {
    const t = accountMessages(locale), q = checkMessages(locale);
    if (down) {
      test(`${locale}: actual ${down} auth failure is recoverable and retains input`, async ({ page }, info) => {
        await page.goto(accountPath(locale, down === 'mailpit' ? 'reset' : 'login'));
        if (down !== 'backend') {
          await page.getByLabel(t.email, { exact: true }).fill('radar-a@example.test');
          if (down !== 'mailpit') await page.getByLabel(t.password, { exact: true }).fill(password);
          await page.getByRole('button', { name: t.submit, exact: true }).click();
          if (down === 'mailpit') await expect(page.locator('.account-form').getByRole('status')).toContainText(t.sent);
          else await expect(page.locator('.account-form').getByRole('alert')).toContainText(t.error);
          await expect(page.getByLabel(t.email, { exact: true })).toHaveValue('radar-a@example.test');
        } else {
          await page.getByLabel(t.email, { exact: true }).fill('radar-a@example.test');
          await page.getByLabel(t.password, { exact: true }).fill(password);
          await page.getByRole('button', { name: t.submit, exact: true }).click();
          await expect(page.locator('.account-form').getByRole('alert')).toContainText(t.error);
        }
        await page.screenshot({ path: info.outputPath(`${locale}-${down}.png`) });
      });
      continue;
    }
    test(`${locale}: guest draft → explicit signup/verify → confirm → independent device → logout`, async ({ page, browser }, info) => {
      await guestDraft(page, locale);
      expect(await page.evaluate(() => sessionStorage.length)).toBe(0);
      await page.getByRole('button', { name: t.save, exact: true }).click();
      await expect(page).toHaveURL(new RegExp(accountPath(locale, 'login')));
      const intent = await page.evaluate(key => JSON.parse(sessionStorage.getItem(key)!), handoff);
      expect(intent.input.answers).toEqual({ contract: true }); expect(intent.result).toBeUndefined();
      const email = `save-${locale}-${Date.now()}@example.test`;
      await page.getByRole('link', { name: t.signup, exact: true }).click();
      await expect(page).toHaveURL(new RegExp(accountPath(locale, 'signup')));
      await expect(page.getByLabel(t.confirmPassword, { exact: true })).toBeVisible();
      await page.getByLabel(t.email, { exact: true }).fill(email);
      await page.getByLabel(t.password, { exact: true }).fill(password);
      await page.getByLabel(t.confirmPassword, { exact: true }).fill(password);
      await page.locator('input[name="account-declaration"]').check();
      await page.getByRole('button', { name: t.submit, exact: true }).click();
      await expect(page).toHaveURL(new RegExp(accountPath(locale, 'verify')));
      expect((await api(page.context(), '/api/v1/saved-checks/')).status()).toBe(401);
      const verify = await page.context().newPage();
      await verify.goto(await mailLink(email, locale === 'de' ? 'bestaetigen' : 'verify'));
      await expect(verify.getByRole('button', { name: t.verify, exact: true })).toBeVisible();
      expect(shell(`from allauth.account.models import EmailAddress;print(EmailAddress.objects.get(email='${email}').verified)`).trim().endsWith('False')).toBe(true);
      await verify.getByRole('button', { name: t.verify, exact: true }).click();
      await expect.poll(() => shell(`from allauth.account.models import EmailAddress;print(EmailAddress.objects.get(email='${email}').verified)`).trim().endsWith('True')).toBe(true);
      await verify.close(); await page.bringToFront(); await page.evaluate(() => window.dispatchEvent(new Event('focus')));
      await expect(page.getByTestId('save-confirmation')).toBeVisible();
      expect((await (await api(page.context(), '/api/v1/saved-checks/')).json()).results).toHaveLength(0);
      await page.getByRole('button', { name: t.confirmSave, exact: true }).click();
      await expect(page.locator('.saved-record')).toContainText(t.draft);
      const savedUrl = page.url();
      expect(await page.evaluate(key => sessionStorage.getItem(key), handoff)).toBeNull();
      await page.screenshot({ path: info.outputPath(`${locale}-saved-draft.png`) });
      const device = await browser.newContext(); const second = await device.newPage();
      await login(second, locale, email, new URL(savedUrl).pathname);
      await expect(second.locator('.saved-record')).toContainText(t.historicIntro);
      await expect(second.locator('.saved-record')).toContainText(q.yes);
      await device.close();
      await page.getByRole('button', { name: t.logout, exact: true }).click();
      await expect(page).toHaveURL(new RegExp(accountPath(locale, 'login')));
      expect((await api(page.context(), new URL(savedUrl).pathname.replace(`/${locale}/radar/${locale === 'de' ? 'pruefungen' : 'checks'}/`, '/api/v1/saved-checks/'))).status()).toBe(401);
      await expect(page.locator('.saved-record')).toHaveCount(0);
      await login(page, locale, 'radar-b@example.test');
      expect((await page.goto(savedUrl))?.status()).toBe(404);
      await expect(page.locator('.saved-record')).toHaveCount(0);
      await expect(page.getByText(email, { exact: true })).toHaveCount(0);
    });
    test(`${locale}: Radar defaults/off, company without cases, draft update, conflict, deletion, isolation`, async ({ page, browser }, info) => {
      await login(page, locale);
      const company = await (await page.request.get(`/api/v1/companies/by-slug/${locale === 'de' ? 'finder-leer' : 'finder-empty'}/?locale=${locale}`)).json();
      expect((await api(page.context(), `/api/v1/watches/${company.id}/`, 'DELETE')).status()).toBe(204);
      const put = await api(page.context(), `/api/v1/watches/${company.id}/`, 'PUT', {});
      expect(put.status()).toBe(200); expect((await put.json()).events).toBe(false);
      await page.goto(radarPath(locale)); await expect(page.locator('.saved-card').filter({ hasText: 'Discovery Empty' })).toBeVisible();
      const watch = page.locator('.saved-card').filter({ hasText: 'Discovery Empty' });
      await expect(watch.getByRole('checkbox', { name: t.events })).not.toBeChecked();
      await watch.getByRole('checkbox', { name: t.events }).check(); await watch.getByRole('button', { name: t.saveSettings }).click();
      await expect(watch.getByRole('status')).toHaveText(t.saved);
      const id = await saveDraft(page, locale);
      const foreign = await browser.newContext(); const other = await foreign.newPage(); await login(other, locale, 'radar-b@example.test');
      expect((await api(foreign, `/api/v1/saved-checks/${id}/`)).status()).toBe(404); await foreign.close();
      const body = await (await api(page.context(), `/api/v1/saved-checks/${id}/`)).json();
      const input = { flow: body.flow, case_id: body.case_id, definition_version: body.definition_version, mode: body.mode, answers: body.answers };
      expect((await api(page.context(), `/api/v1/saved-checks/${id}/`, 'PATCH', input, { 'If-Match': '"1"' })).status()).toBe(200);
      await page.getByRole('button', { name: t.delete, exact: true }).click(); await page.getByRole('button', { name: t.confirmDelete, exact: true }).click();
      await expect(page.locator('.saved-record').getByRole('alert')).toContainText(t.conflict);
      await page.locator('.saved-record').getByRole('button', { name: t.retry, exact: true }).click();
      await expect(page.locator('.saved-record').getByRole('alert')).toHaveCount(0);
      await expect(page.getByRole('button', { name: t.confirmDelete, exact: true })).toHaveCount(0);
      await page.getByRole('button', { name: t.delete, exact: true }).click(); await page.getByRole('button', { name: t.confirmDelete, exact: true }).click();
      await expect(page).toHaveURL(new RegExp(radarPath(locale, 'checks') + '$'));
      expect((await api(page.context(), `/api/v1/saved-checks/${id}/`)).status()).toBe(404);
      await page.screenshot({ path: info.outputPath(`${locale}-radar-history.png`) });
    });
    test(`${locale}: transient deletion error retries without repeating the mutation`, async ({ page }) => {
      await login(page, locale);
      const id = await saveDraft(page, locale), path = `/api/v1/saved-checks/${id}/`;
      let interrupted = false;
      await page.route(`**${path}**`, async route => {
        if (route.request().method() === 'DELETE' && !interrupted) {
          interrupted = true;
          await route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ code: 'SERVICE_UNAVAILABLE' }) });
        } else await route.continue();
      });
      try {
        await page.getByRole('button', { name: t.delete, exact: true }).click();
        await page.getByRole('button', { name: t.confirmDelete, exact: true }).click();
        await expect(page.locator('.saved-record').getByRole('alert')).toBeVisible();
        await page.locator('.saved-record').getByRole('button', { name: t.retry, exact: true }).click();
        await expect(page.locator('.saved-record').getByRole('alert')).toHaveCount(0);
        await expect(page.getByRole('button', { name: t.confirmDelete, exact: true })).toHaveCount(0);
        expect((await api(page.context(), path)).status()).toBe(200);
        await page.getByRole('button', { name: t.delete, exact: true }).click();
        await page.getByRole('button', { name: t.confirmDelete, exact: true }).click();
        await expect(page).toHaveURL(new RegExp(radarPath(locale, 'checks') + '$'));
        expect((await api(page.context(), path)).status()).toBe(404);
        expect(interrupted).toBe(true);
      } finally {
        await page.unrouteAll({ behavior: 'wait' });
      }
    });
    test(`${locale}: gateway CSRF, bounded input, genuine atomic quota and no-JS form safety`, async ({ page, browser }) => {
      await login(page, locale);
      expect((await api(page.context(), '/api/v1/preferences/', 'PATCH', { locale }, { Origin: 'https://foreign.example.test' })).status()).toBe(403);
      expect((await api(page.context(), '/_allauth/browser/v1/auth/reauthenticate', 'POST', { password }, { Origin: 'https://foreign.example.test' })).status()).toBe(403);
      expect((await api(page.context(), '/api/v1/preferences/', 'PATCH', { locale, padding: 'x'.repeat(32768) })).status()).toBe(400);
      reset();
      for (let index = 0; index < 120; index++) expect((await api(page.context(), '/api/v1/preferences/', 'PATCH', { locale })).status()).toBe(200);
      const limited = await api(page.context(), '/api/v1/preferences/', 'PATCH', { locale }); expect(limited.status()).toBe(429); expect(limited.headers()['retry-after']).toBe('60');
      const noJs = await browser.newContext({ javaScriptEnabled: false }); const plain = await noJs.newPage(); await plain.goto(accountPath(locale, 'login'));
      await expect(plain.getByText(t.noJs, { exact: true })).toBeVisible(); await expect(plain.locator('input[type=password]')).toHaveCount(0);
      await noJs.close();
    });
    test(`${locale}: cancellation and expired handoff never create records`, async ({ page }) => {
      await login(page, locale); await guestDraft(page, locale); await page.getByRole('button', { name: t.save, exact: true }).click();
      await expect(page.getByTestId('save-confirmation')).toBeVisible(); await page.getByTestId('save-confirmation').getByRole('button', { name: t.cancel }).click();
      expect(await page.evaluate(key => sessionStorage.getItem(key), handoff)).toBeNull();
      await page.evaluate(key => sessionStorage.setItem(key, JSON.stringify({ expires: Date.now() - 1 })), handoff);
      await page.reload(); await expect(page.getByRole('status').filter({ hasText: t.expired })).toBeVisible();
      expect(await page.evaluate(key => sessionStorage.getItem(key), handoff)).toBeNull();
    });
    test(`${locale}: real library failed-login throttling uses shared Valkey`, async ({ page }) => {
      await page.goto(accountPath(locale, 'login'));
      await page.request.get('/_allauth/browser/v1/config');
      let status = 0;
      for (let index = 0; index < 35 && status !== 429; index++) {
        const response = await api(page.context(), '/_allauth/browser/v1/auth/login', 'POST', { email: 'radar-a@example.test', password: 'Wrong-synthetic-password-123' }); status = response.status(); expect([400, 429]).toContain(status);
      }
      expect(status).toBe(429);
    });
    test(`${locale}: completed update/copy, historical rules and explicit compatible recheck`, async ({ page }) => {
      await login(page, locale);
      const item = await (await page.request.get('/api/v1/cases/by-slug/finder-version/?locale=en')).json();
      const start = await (await page.request.get(`/api/v1/cases/${item.id}/check/`)).json();
      const input = { flow: 'case', case_id: item.id, definition_version: start.definition_version, mode: 'check', answers: { contract: false } };
      const response = await api(page.context(), '/api/v1/saved-checks/', 'POST', input, { 'Idempotency-Key': crypto.randomUUID() }); expect(response.status()).toBe(201);
      const row = await response.json(); await page.goto(radarPath(locale, 'checks', row.id));
      await page.getByRole('button', { name: t.continue, exact: true }).click();
      await expect(page.getByTestId('check-result')).toBeVisible();
      await page.getByRole('button', { name: t.save, exact: true }).click(); await expect(page.getByTestId('save-confirmation')).toBeVisible();
      await page.getByRole('button', { name: t.updateSave, exact: true }).click(); await expect(page.locator('.saved-record')).toBeVisible();
      expect((await (await api(page.context(), `/api/v1/saved-checks/${row.id}/`)).json()).record_version).toBe(2);
      shell("from apps.cases.models import Case;from apps.cases.editorial import publish_case,draft_payload,fingerprint;from django.contrib.auth import get_user_model;c=Case.objects.get(slug_en='finder-version');d=c.draft;d.summary_en+=' Synthetic account recheck.';d.save();publish_case(case_id=c.pk,actor=get_user_model().objects.get(email='synthetic@example.test'),expected_fingerprint=fingerprint(draft_payload(c,d)),reason='Synthetic account history test')");
      await page.reload(); await expect(page.locator('.saved-record')).toContainText(t.changed);
      await page.getByRole('button', { name: t.recheck, exact: true }).click();
      await expect(page.getByRole('heading', { name: t.reviewTransfer })).toBeVisible();
      await page.getByRole('button', { name: t.confirmTransfer, exact: true }).click();
      await expect(page.getByTestId('check-result')).toBeVisible();
      await page.getByRole('button', { name: t.save, exact: true }).click();
      await expect(page.getByTestId('save-confirmation')).toBeVisible(); await expect(page.getByRole('button', { name: t.updateSave, exact: true })).toHaveCount(0);
      await page.getByRole('button', { name: t.confirmSave, exact: true }).click(); await expect(page.locator('.saved-record')).toBeVisible();
      expect(page.url()).not.toContain(row.id);
      const old = await (await api(page.context(), `/api/v1/saved-checks/${row.id}/`)).json(); expect(old.historical.result.outcome).toBe('not_match'); expect(old.record_version).toBe(2);
    });
    test(`${locale}: saved recheck waits for the current account after reload`, async ({ page }) => {
      await login(page, locale);
      const item = await (await page.request.get('/api/v1/cases/by-slug/finder-version/?locale=en')).json();
      const start = await (await page.request.get(`/api/v1/cases/${item.id}/check/`)).json();
      const response = await api(page.context(), '/api/v1/saved-checks/', 'POST', {
        flow: 'case', case_id: item.id, definition_version: start.definition_version,
        mode: 'check', answers: { contract: false },
      }, { 'Idempotency-Key': crypto.randomUUID() });
      expect(response.status()).toBe(201);
      const row = await response.json();
      await page.goto(radarPath(locale, 'checks', row.id));
      await expect(page.locator('.saved-record')).toBeVisible();
      let release!: () => void;
      const gate = new Promise<void>(resolve => { release = resolve; });
      await page.route('**/api/v1/preferences/**', async route => {
        const reply = await route.fetch();
        await gate;
        await route.fulfill({ response: reply });
      });
      try {
        await page.reload();
        await expect(page.getByRole('status').filter({ hasText: q.loading })).toBeVisible();
        await expect(page.getByRole('button', { name: t.recheck, exact: true })).toHaveCount(0);
        release();
        await page.getByRole('button', { name: t.recheck, exact: true }).click();
        await expect(page.getByRole('heading', { name: t.reviewTransfer })).toBeVisible();
      } finally {
        release();
        await page.unrouteAll({ behavior: 'wait' });
      }
    });
    for (const invalidation of ['logout', 'account switch'] as const) {
      test(`${locale}: saved recheck rejects a delayed response after ${invalidation}`, async ({ page }) => {
        await login(page, locale);
        const id = await saveDraft(page, locale);
        let release!: () => void, received!: () => void;
        const gate = new Promise<void>(resolve => { release = resolve; });
        const requested = new Promise<void>(resolve => { received = resolve; });
        await page.route(`**/api/v1/saved-checks/${id}/recheck/**`, async route => {
          const reply = await route.fetch();
          expect(reply.status()).toBe(200);
          received();
          await gate;
          // Session invalidation unmounts the record and aborts its request.
          await route.fulfill({ response: reply }).catch(() => {});
        });
        try {
          await page.getByRole('button', { name: t.recheck, exact: true }).click();
          await requested;
          if (invalidation === 'logout') {
            await page.getByRole('button', { name: t.logout, exact: true }).click();
            await expect(page).toHaveURL(new RegExp(accountPath(locale, 'login')));
          } else {
            expect([200, 401]).toContain((await api(page.context(), '/_allauth/browser/v1/auth/session', 'DELETE')).status());
            const other = await page.context().newPage();
            await login(other, locale, 'radar-b@example.test');
            await other.close();
            await page.bringToFront();
            await page.evaluate(() => window.dispatchEvent(new Event('focus')));
            await expect(page.locator('.saved-record')).toHaveCount(0);
          }
          release();
          await page.unrouteAll({ behavior: 'wait' });
          await expect(page.getByRole('heading', { name: t.reviewTransfer })).toHaveCount(0);
          await expect(page.getByTestId('check-result')).toHaveCount(0);
          expect(await page.evaluate(key => sessionStorage.getItem(key), handoff)).toBeNull();
        } finally {
          release();
          await page.unrouteAll({ behavior: 'wait' });
        }
      });
    }
    test(`${locale}: discovery history, locale preferences and current restrictions`, async ({ page }, info) => {
      await login(page, locale);
      let state = await (await page.request.get('/api/v1/discovery/')).json();
      for (let index = 0; state.state === 'question' && index < 50; index++) {
        const response = await api(page.context(), '/api/v1/discovery/', 'POST', { definition_version: state.definition_version, answers: { ...state.canonical_answers, [state.question.id]: null } }); expect(response.status()).toBe(200); state = await response.json();
      }
      expect(state.state).toBe('complete');
      const saved = await api(page.context(), '/api/v1/saved-checks/', 'POST', { flow: 'discovery', definition_version: state.definition_version, mode: 'check', answers: state.canonical_answers }, { 'Idempotency-Key': crypto.randomUUID() }); expect(saved.status()).toBe(201);
      const row = await saved.json(); await page.goto(radarPath(locale, 'checks', row.id)); await expect(page.locator('.saved-record')).toContainText(t.historicIntro);
      const other = locale === 'de' ? 'en' : 'de'; await page.getByRole('link', { name: other === 'de' ? 'DE' : 'EN', exact: true }).click(); await expect(page).toHaveURL(new RegExp(radarPath(other, 'checks', row.id) + '$'));
      await page.screenshot({ path: info.outputPath(`${locale}-discovery-history.png`) });
      await page.goto(radarPath(locale, 'settings')); await page.getByLabel(t.language).selectOption(other); await page.getByRole('button', { name: t.saveSettings, exact: true }).click(); await expect(page).toHaveURL(new RegExp(radarPath(other, 'settings') + '$'));
      expect((await (await api(page.context(), '/api/v1/preferences/')).json()).locale).toBe(other);
    });
    test(`${locale}: verified staff password login and protected editorial access`, async ({ page }, info) => {
      await page.goto(accountPath(locale, 'login') + '?next=/staff/');
      await page.getByLabel(t.email, { exact: true }).fill('synthetic@example.test'); await page.getByLabel(t.password, { exact: true }).fill(password); await page.getByRole('button', { name: t.submit, exact: true }).click();
      await expect(page).toHaveURL(/\/staff\/$/); await expect(page.locator('#content')).toBeVisible();
      await page.goto(radarPath(locale, 'settings'));
      await expect(page.locator('input[autocomplete="one-time-code"]')).toHaveCount(0);
      await expect(page.locator('.account-form')).not.toContainText(/TOTP|second factor|Zweiter Faktor|recovery codes|Wiederherstellungscodes/i);
      await page.screenshot({ path: info.outputPath(`${locale}-staff-password.png`) });
    });
    test(`${locale}: email becomes primary only after confirmation and reset requires explicit action`, async ({ page }, info) => {
      // Two real mail deliveries and multiple Docker management probes share
      // this workflow budget; individual action and polling limits stay bounded.
      test.setTimeout(120000);
      const email = `credentials-${locale}-${Date.now()}@example.test`, replacement = email.replace('credentials-', 'replacement-');
      shell(`from django.contrib.auth import get_user_model;from allauth.account.models import EmailAddress;u=get_user_model().objects.create_user('${email}','${password}');EmailAddress.objects.create(user=u,email=u.email,verified=True,primary=True)`);
      await login(page, locale, email, radarPath(locale, 'settings'));
      await page.getByLabel(t.currentPassword, { exact: true }).fill(password); await page.getByRole('button', { name: t.reauthenticate, exact: true }).click(); await expect(page.getByRole('status')).toHaveText(t.saved);
      await page.getByLabel(t.email, { exact: true }).fill(replacement); await page.getByRole('button', { name: t.changeEmail, exact: true }).click(); await expect(page.getByRole('status')).toHaveText(t.sent);
      expect(shell(`from django.contrib.auth import get_user_model;print(get_user_model().objects.filter(email='${email}').exists())`).trim().endsWith('True')).toBe(true);
      await page.goto(await mailLink(replacement, locale === 'de' ? 'bestaetigen' : 'verify')); await page.getByRole('button', { name: t.verify, exact: true }).click();
      await expect.poll(() => shell(`from django.contrib.auth import get_user_model;print(get_user_model().objects.filter(email='${replacement}').exists())`).trim().endsWith('True')).toBe(true);
      await api(page.context(), '/_allauth/browser/v1/auth/session', 'DELETE');
      await page.goto(accountPath(locale, 'reset')); await page.getByLabel(t.email, { exact: true }).fill(replacement); await page.getByRole('button', { name: t.submit, exact: true }).click(); await expect(page.getByRole('status')).toHaveText(t.sent);
      await page.goto(await mailLink(replacement, locale === 'de' ? 'passwort-zuruecksetzen' : 'reset-password'));
      await page.getByLabel(t.newPassword, { exact: true }).fill(password + '-reset'); await page.getByLabel(t.confirmPassword, { exact: true }).fill(password + '-reset');
      expect(shell(`from django.contrib.auth import get_user_model;print(get_user_model().objects.get(email='${replacement}').check_password('${password}'))`).trim().endsWith('True')).toBe(true);
      await page.getByRole('button', { name: t.submit, exact: true }).click();
      await expect.poll(() => shell(`from django.contrib.auth import get_user_model;print(get_user_model().objects.get(email='${replacement}').check_password('${password}-reset'))`).trim().endsWith('True')).toBe(true);
      await login(page, locale, replacement, radarPath(locale, 'settings'), password + '-reset');
      await page.screenshot({ path: info.outputPath(`${locale}-settings.png`) });
      await page.getByLabel(t.currentPassword, { exact: true }).fill(password + '-reset'); await page.getByRole('button', { name: t.reauthenticate, exact: true }).click();
      await page.getByLabel(t.newPassword, { exact: true }).fill(password + '-changed'); await page.getByRole('button', { name: t.changePassword, exact: true }).click();
      await expect(page).toHaveURL(new RegExp(accountPath(locale, 'login')));
      await login(page, locale, replacement, radarPath(locale), password + '-changed');
    });
  }
  if (!down) test('authenticated private history survives real dependency failures and restoration', async ({ page }, info) => {
    test.skip(info.project.name === 'mobile', 'Shared infrastructure failure is exercised once; DE/EN mobile errors are separate.');
    test.setTimeout(180000);
    await login(page, 'en'); const id = await saveDraft(page, 'en');
    const before = await (await api(page.context(), `/api/v1/saved-checks/${id}/`)).json();
    function service(action: 'stop' | 'up', name: string) {
      if (process.env.DISCOVERY_QA_PROJECT !== project || !['db', 'backend', 'valkey', 'mailpit'].includes(name)) throw new Error('Only fixed disposable dependencies may be stopped');
      execFileSync('docker', ['compose', '-p', project, '-f', 'compose.yaml', '-f', 'compose.test.yaml', action, ...(action === 'up' ? ['-d', '--wait'] : []), name], { cwd: root });
    }
    for (const name of ['valkey', 'db', 'mailpit', 'backend']) {
      try {
        service('stop', name);
        if (name === 'valkey') expect((await api(page.context(), '/api/v1/preferences/', 'PATCH', { locale: 'en' })).status()).toBe(503);
        else if (name === 'mailpit') {
          for (const email of ['radar-a@example.test', 'absent-outage@example.test']) expect((await api(page.context(), '/_allauth/browser/v1/auth/password/request', 'POST', { email })).status()).toBe(200);
        } else expect((await api(page.context(), `/api/v1/saved-checks/${id}/`)).status()).toBe(503);
      } finally { service('up', name); }
      await expect.poll(async () => (await api(page.context(), `/api/v1/saved-checks/${id}/`)).status(), { timeout: 15000 }).toBe(200);
      const after = await (await api(page.context(), `/api/v1/saved-checks/${id}/`)).json(); expect(after.historical).toEqual(before.historical); expect(after.record_version).toBe(before.record_version);
    }
    await page.reload(); await expect(page.locator('.saved-record')).toBeVisible();
  });
}
