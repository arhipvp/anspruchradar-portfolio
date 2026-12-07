import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { expect, test } from '@playwright/test';
import { accountMessages, accountPath, radarPath } from '../src/lib/i18n/accounts';
import { checkMessages } from '../src/lib/i18n/checks';

function qaShell(source: string) {
  if (process.env.DISCOVERY_QA_PROJECT !== 'anspruchradar-accounts-qa') throw new Error('Only the fixed disposable QA may mutate synthetic data');
  return execFileSync('docker', ['compose', '-p', 'anspruchradar-accounts-qa', '-f', 'compose.yaml', '-f', 'compose.test.yaml', 'exec', '-T', 'backend', 'uv', 'run', '--no-sync', 'python', 'manage.py', 'shell', '-c', source], { cwd: fileURLToPath(new URL('../..', import.meta.url)), encoding: 'utf8' });
}
if (process.env.ACCOUNT_QA === '1' && process.env.ACCOUNT_SECURITY_QA === '1' && !process.env.ACCOUNT_DEPENDENCY_DOWN) test.beforeEach(() => {
  // Independent browser scenarios start with independent counters in this QA only.
  // Dedicated quota scenarios perform their full request sequence without a reset.
  qaShell("from redis import Redis;r=Redis.from_url('redis://valkey:6379/2',socket_timeout=1);[r.delete(key) for prefix in ('discovery','checks') for key in r.scan_iter('anspruchradar:'+prefix+':v1:*')]");
});
if (process.env.ACCOUNT_QA === '1' && process.env.ACCOUNT_SECURITY_QA === '1' && !process.env.ACCOUNT_DEPENDENCY_DOWN) test('staff password login, settings and queued security mail', async ({ page }, info) => {
  test.skip(info.project.name === 'mobile', 'Queued security mail is exercised once; mobile staff login is covered separately.');
  test.setTimeout(90000);
  if (process.env.DISCOVERY_QA_PROJECT !== 'anspruchradar-accounts-qa') throw new Error('Only the fixed disposable QA may create synthetic staff');
  const email = `staff-setup-${Date.now()}@example.test`, t = accountMessages('en');
  let password = 'Synthetic-password-123';
  execFileSync('docker', ['compose', '-p', 'anspruchradar-accounts-qa', '-f', 'compose.yaml', '-f', 'compose.test.yaml', 'exec', '-T', 'backend', 'uv', 'run', '--no-sync', 'python', 'manage.py', 'shell', '-c', `from django.contrib.auth import get_user_model;from allauth.account.models import EmailAddress;from django.core.cache import cache;cache.clear();u=get_user_model().objects.create_user('${email}','${password}',is_staff=True);EmailAddress.objects.create(user=u,email=u.email,primary=True,verified=True)`], { cwd: fileURLToPath(new URL('../..', import.meta.url)) });
  await page.goto(accountPath('en', 'login') + '?next=' + encodeURIComponent(radarPath('en', 'settings')));
  await expect(page.locator('.account-form form')).toHaveAttribute('method', 'post');
  await page.getByLabel(t.email, { exact: true }).fill(email); await page.getByLabel(t.password, { exact: true }).fill(password); await page.getByRole('button', { name: t.submit, exact: true }).click();
  await expect(page).toHaveURL(new RegExp(radarPath('en', 'settings') + '$'));
  expect((await page.request.get('/staff/', { maxRedirects: 0 })).status()).toBe(200);
  const compose = ['compose', '-p', 'anspruchradar-accounts-qa', '-f', 'compose.yaml', '-f', 'compose.test.yaml'];
  const cwd = fileURLToPath(new URL('../..', import.meta.url));
  try {
    execFileSync('docker', [...compose, 'stop', 'mailpit'], { cwd });
    const csrf = (await page.context().cookies()).find(row => row.name === 'csrftoken')!.value;
    const changed = await page.request.post('/_allauth/browser/v1/account/password/change', { data: { current_password: password, new_password: password + '-queued' }, headers: { 'X-CSRFToken': csrf } });
    expect([200, 401]).toContain(changed.status()); password += '-queued';
    expect(qaShell("from apps.notifications.models import Delivery;print(Delivery.objects.filter(kind='auth',state__in=['queued','retry','sending']).exists())").trim().endsWith('True')).toBe(true);
  } finally { execFileSync('docker', [...compose, 'up', '-d', '--wait', 'mailpit'], { cwd }); }
  await page.goto(accountPath('en', 'login') + '?next=' + encodeURIComponent(radarPath('en', 'settings')));
  await page.getByLabel(t.email, { exact: true }).fill(email); await page.getByLabel(t.password, { exact: true }).fill(password); await page.getByRole('button', { name: t.submit, exact: true }).click(); await expect(page).toHaveURL(new RegExp(radarPath('en', 'settings') + '$'));
  await page.getByLabel(t.currentPassword, { exact: true }).fill(password); await page.getByRole('button', { name: t.reauthenticate, exact: true }).click(); await expect(page.getByRole('status')).toHaveText(t.saved);
  await expect(page.locator('input[autocomplete="one-time-code"]')).toHaveCount(0);
  await expect(page.locator('.account-form')).not.toContainText(/TOTP|second factor|recovery codes/i);
  await page.screenshot({ path: info.outputPath('staff-settings.png') });
  await page.getByRole('button', { name: t.logout, exact: true }).click();
  await expect(page).toHaveURL(new RegExp(accountPath('en', 'login') + '$'));
  await page.getByLabel(t.email, { exact: true }).fill(email); await page.getByLabel(t.password, { exact: true }).fill(password); await page.getByRole('button', { name: t.submit, exact: true }).click();
  await expect(page).toHaveURL(/\/en\/radar\/$/);
  expect((await page.request.get('/staff/', { maxRedirects: 0 })).status()).toBe(200);
});

if (process.env.ACCOUNT_QA === '1' && process.env.ACCOUNT_SECURITY_QA === '1' && !process.env.ACCOUNT_DEPENDENCY_DOWN) test('a cancelled resumed check does not retain the old update target', async ({ page }) => {
  test.setTimeout(60000);
  const t = accountMessages('en'), q = checkMessages('en'), email = `cancel-${Date.now()}@example.test`, password = 'Synthetic-password-123';
  qaShell(`from django.contrib.auth import get_user_model;from allauth.account.models import EmailAddress;from django.core.cache import cache;cache.clear();u=get_user_model().objects.create_user('${email}','${password}');EmailAddress.objects.create(user=u,email=u.email,verified=True,primary=True)`);
  await page.goto(accountPath('en', 'login')); await page.getByLabel(t.email, { exact: true }).fill(email); await page.getByLabel(t.password, { exact: true }).fill(password); await page.getByRole('button', { name: t.submit, exact: true }).click(); await expect(page).toHaveURL(/\/en\/radar\/$/);
  const item = await (await page.request.get('/api/v1/cases/by-slug/check-fee/?locale=en')).json();
  const start = await (await page.request.get(`/api/v1/cases/${item.id}/check/`)).json(), csrf = (await page.context().cookies()).find(row => row.name === 'csrftoken')!.value;
  const response = await page.request.post('/api/v1/saved-checks/', { data: { flow: 'case', case_id: item.id, definition_version: start.definition_version, mode: 'check', answers: { contract: false } }, headers: { 'X-CSRFToken': csrf, 'Idempotency-Key': crypto.randomUUID() } }); expect(response.status()).toBe(201); const row = await response.json();
  await page.goto(radarPath('en', 'checks', row.id)); await page.getByRole('button', { name: t.continue, exact: true }).click(); await expect(page.getByTestId('check-result')).toBeVisible();
  await page.getByRole('link', { name: q.cancel, exact: true }).click(); await expect(page).toHaveURL(new RegExp(item.paths.en + '$'));
  await page.locator(`a[href="${item.paths.en}check/"]`).click();
  await page.getByRole('radio', { name: q.no, exact: true }).check(); await page.getByRole('button', { name: q.next + ' →', exact: true }).click(); await expect(page.getByTestId('check-result')).toBeVisible();
  await page.getByRole('button', { name: t.save, exact: true }).click(); await expect(page.getByTestId('save-confirmation')).toBeVisible(); await expect(page.getByRole('button', { name: t.updateSave, exact: true })).toHaveCount(0);
  await page.getByTestId('save-confirmation').getByRole('button', { name: t.cancel, exact: true }).click();
  expect((await (await page.request.get('/api/v1/saved-checks/')).json()).results).toHaveLength(1);
});

if (process.env.ACCOUNT_QA === '1' && process.env.ACCOUNT_SECURITY_QA === '1' && !process.env.ACCOUNT_DEPENDENCY_DOWN) test('historical results retain access to material after check/profile removal', async ({ page }, info) => {
  test.setTimeout(90000);
  const t = accountMessages('en'), stamp = Date.now(), email = `history-${stamp}@example.test`, password = 'Synthetic-password-123';
  const created = qaShell(`import copy,json;from django.contrib.auth import get_user_model;from django.core.cache import cache;from allauth.account.models import EmailAddress;from apps.cases.models import Case,CaseDraft;from apps.cases.editorial import publish_case,draft_payload,fingerprint;cache.clear();u=get_user_model().objects.create_user('${email}','${password}');EmailAddress.objects.create(user=u,email=u.email,verified=True,primary=True);base=Case.objects.get(slug_en='finder-fee');d=base.draft;c=Case.objects.create(slug_de='history-${stamp}',slug_en='history-${stamp}');c.companies.set(base.companies.all());c.products.set(base.products.all());c.legal_entities.set(base.legal_entities.all());values={f.name:copy.deepcopy(getattr(d,f.name)) for f in CaseDraft._meta.fields if f.name not in {'id','case','updated_at'}};values.update(title_de='Synthetic history ${stamp}',title_en='Synthetic history ${stamp}');draft=CaseDraft.objects.create(case=c,**values);r=publish_case(case_id=c.pk,actor=get_user_model().objects.get(email='synthetic@example.test'),expected_fingerprint=fingerprint(draft_payload(c,draft)),reason='Isolated synthetic history fixture');print(json.dumps({'id':str(c.pk),'version':str(r.pk)}))`);
  const target = JSON.parse(created.trim().split('\n').at(-1)!);
  try {
    await page.goto(accountPath('en', 'login')); await page.getByLabel(t.email, { exact: true }).fill(email); await page.getByLabel(t.password, { exact: true }).fill(password); await page.getByRole('button', { name: t.submit, exact: true }).click(); await expect(page).toHaveURL(/\/en\/radar\/$/);
    const csrf = (await page.context().cookies()).find(row => row.name === 'csrftoken')!.value;
    const post = (path: string, data: unknown, headers = {}) => page.request.post(path, { data, headers: { 'X-CSRFToken': csrf, ...headers } });
    const single = await post('/api/v1/saved-checks/', { flow: 'case', case_id: target.id, definition_version: target.version, mode: 'check', answers: { contract: false } }, { 'Idempotency-Key': crypto.randomUUID() }); expect(single.status()).toBe(201); const row = await single.json();
    let state = await (await page.request.get('/api/v1/discovery/')).json();
    for (let index = 0; state.state === 'question' && index < 50; index++) { const response = await post('/api/v1/discovery/', { definition_version: state.definition_version, answers: { ...state.canonical_answers, [state.question.id]: null } }); expect(response.status()).toBe(200); state = await response.json(); }
    expect(state.state).toBe('complete');
    const general = await post('/api/v1/saved-checks/', { flow: 'discovery', definition_version: state.definition_version, mode: 'check', answers: state.canonical_answers }, { 'Idempotency-Key': crypto.randomUUID() }); expect(general.status()).toBe(201); const list = await general.json();
    qaShell(`from apps.cases.models import Case;from apps.cases.editorial import publish_case,draft_payload,fingerprint;from django.contrib.auth import get_user_model;c=Case.objects.get(pk='${target.id}');d=c.draft;d.kind='information';d.check_definition={};d.discovery_profile={};d.save();publish_case(case_id=c.pk,actor=get_user_model().objects.get(email='synthetic@example.test'),expected_fingerprint=fingerprint(draft_payload(c,d)),reason='Synthetic informational revision')`);
    await page.goto(radarPath('en', 'checks', row.id)); await expect(page.locator('.saved-record')).toContainText(t.checkUnavailable); await expect(page.getByRole('button', { name: t.recheck, exact: true })).toHaveCount(0); await expect(page.getByRole('link', { name: t.openPublic + ' →', exact: true })).toBeVisible();
    await page.goto(radarPath('en', 'checks', list.id)); const candidate = page.locator('.saved-card').filter({ hasText: `Synthetic history ${stamp}` }); await expect(candidate).toContainText(t.notInFinder); await expect(candidate.getByRole('link', { name: t.openPublic + ' →', exact: true })).toBeVisible();
    await candidate.scrollIntoViewIfNeeded(); await page.screenshot({ path: info.outputPath('historical-material.png') });
    const after = await (await page.request.get(`/api/v1/saved-checks/${row.id}/`)).json(); expect(after.historical).toEqual(row.historical);
  } finally {
    qaShell(`from apps.cases.models import Case;from apps.cases.editorial import withdraw_case;from django.contrib.auth import get_user_model;c=Case.objects.get(pk='${target.id}');withdraw_case(case_id=c.pk,revision_id=c.current_revision_id,actor=get_user_model().objects.get(email='synthetic@example.test'),reason='Isolated synthetic fixture cleanup')`);
  }
});
