import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { expect, test, type Page } from '@playwright/test';
import { accountMessages, accountPath, radarPath } from '../src/lib/i18n/accounts';
import { notificationMessages } from '../src/lib/i18n/notifications';
import type { Locale } from '../src/lib/i18n';

const cwd = fileURLToPath(new URL('../..', import.meta.url)), project = 'anspruchradar-accounts-qa';
const compose = ['compose','-p',project,'-f','compose.yaml','-f','compose.test.yaml','-f','compose.notifications-test.yaml'];
const down = process.env.ACCOUNT_DEPENDENCY_DOWN ?? '';
type Fixture = { case: string; email: string; companies: { id: string; name: string; path: string }[] };
function shell(source: string) {
  if (process.env.NOTIFICATION_QA !== '1' || process.env.DISCOVERY_QA_PROJECT !== project) throw new Error('Only fixed disposable notification QA');
  return execFileSync('docker', [...compose, 'exec','-T','-e','NOTIFICATION_QA=isolated-synthetic-only','backend','uv','run','--no-sync','python','manage.py','shell','-c',source], {cwd, encoding:'utf8'}).trim().split('\n').at(-1)!;
}
function setup(locale: Locale) { return JSON.parse(shell(`import sys,json;sys.path.insert(0,'/app/tests');from notifications_seed import fixture;print(json.dumps(fixture('${Date.now()}-${locale}', '${locale}')))`)) as Fixture; }
function service(action: 'stop'|'up', name: string) {
  if (!['worker-news','worker-auth','beat','worker','mailpit','valkey'].includes(name) || process.env.DISCOVERY_QA_PROJECT !== project) throw new Error('Only own QA service');
  execFileSync('docker',[...compose,action==='up'?'up':'stop',...(action==='up'?['-d','--no-deps','--no-recreate','--wait','--wait-timeout','90']:[]),name],{cwd});
}
async function api(page: Page, path: string, method='GET', data?: unknown) {
  const csrf=(await page.context().cookies()).find(v=>v.name==='csrftoken')?.value ?? '';
  return page.request.fetch(path,{method,...(data===undefined?{}:{data}),headers:{'X-CSRFToken':csrf}});
}
async function login(page: Page, locale: Locale, email: string) {
  const t=accountMessages(locale); await page.goto(accountPath(locale,'login')); await page.getByLabel(t.email,{exact:true}).fill(email); await page.getByLabel(t.password,{exact:true}).fill('Synthetic-password-123'); await page.getByRole('button',{name:t.submit,exact:true}).click(); await expect(page).toHaveURL(new RegExp(radarPath(locale)+'$'));
}
function confirm(f: Fixture) {
  return JSON.parse(shell(`import json,uuid;from apps.cases.models import Case;from apps.cases.editorial import confirm_event;from django.contrib.auth import get_user_model;from django.utils import timezone;c=Case.objects.get(pk='${f.case}');e=confirm_event(case_id=c.pk,actor=get_user_model().objects.get(email='synthetic@example.test'),revision_id=c.current_revision_id,confirmation_key=uuid.uuid4(),reason='Synthetic browser-confirmed event',title_de='Bestätigte Testnachricht',title_en='Confirmed synthetic update',summary_de='Nur synthetische Testdaten.',summary_en='Synthetic test data only.',event_date=timezone.localdate());print(json.dumps({'id':str(e.pk),'key':str(e.confirmation_key)}))`)) as {id:string;key:string};
}
function messages(email: string) {
  return JSON.parse(shell(`import json,urllib.request;ms=json.load(urllib.request.urlopen('http://mailpit:8025/api/v1/messages'));ids=[m['ID'] for m in ms['messages'] if any(t['Address']=='${email}' for t in m['To'])];print(json.dumps([json.load(urllib.request.urlopen('http://mailpit:8025/api/v1/message/'+i)) for i in ids]))`)) as {Text:string;MessageID:string}[];
}
function cleanup(f: Fixture) { shell(`from apps.cases.models import Case;from apps.cases.editorial import withdraw_case;from django.contrib.auth import get_user_model;c=Case.objects.get(pk='${f.case}');withdraw_case(case_id=c.pk,actor=get_user_model().objects.get(email='synthetic@example.test'),revision_id=c.current_revision_id,reason='Isolated notification fixture cleanup')`); }

if (process.env.NOTIFICATION_QA==='1') {
  test.setTimeout(90000);
  test.beforeEach(()=>{if (!down) shell("from django.core.cache import cache;cache.clear();from redis import Redis;r=Redis.from_url('redis://valkey:6379/2');[r.delete(k) for prefix in ('private','accounts','unsubscribe') for k in r.scan_iter('anspruchradar:'+prefix+':v1:*')]");});
  for (const locale of ['de','en'] as const) {
    const a=accountMessages(locale),t=notificationMessages(locale);
    if (down) {
      if (down==='db'||down==='backend') test(`${locale}: notification outage is not an empty inbox`,async({page})=>{
        const session=process.env.NOTIFICATION_QA_SESSION;
        if (!session) throw new Error('A verified synthetic owner must be prepared before the outage');
        await page.context().addCookies([{name:'sessionid',value:session,url:process.env.E2E_BASE_URL ?? 'http://localhost:18084'}]);
        await page.goto(radarPath(locale,'notifications'));await expect(page.getByText(t.empty,{exact:true})).toHaveCount(0);
        expect((await page.request.get('/api/v1/notifications/')).status()).toBe(503);
        expect((await page.request.get('/_allauth/browser/v1/auth/session')).status()).toBe(503);
      });
      if (down==='valkey') test(`${locale}: unsubscribe fails closed when its counter is down`,async({page})=>{await page.goto(locale==='de'?'/de/benachrichtigungen/abbestellen/#token=synthetic-invalid':'/en/notifications/unsubscribe/#token=synthetic-invalid');await expect(page.locator('.account-form').getByRole('alert')).toContainText(a.error);});
      continue;
    }
    test(`${locale}: company opt-in → confirmed event → one inbox/mail → public case → anonymous opt-out`,async({page,browser},info)=>{
      const f=setup(locale);
      try {
        await login(page,locale,f.email);
        for (const company of f.companies) {await page.goto(company.path);await page.getByRole('button',{name:a.saveCompany,exact:true}).click();await expect(page).toHaveURL(new RegExp(radarPath(locale)+'$'));}
        await page.goto(radarPath(locale));
        for (const company of f.companies) {const card=page.locator('.saved-card').filter({hasText:company.name});await card.getByRole('checkbox',{name:a.events,exact:true}).check();await card.getByRole('button',{name:a.saveSettings,exact:true}).click();await expect(card.getByRole('status')).toHaveText(a.saved);}
        confirm(f); await page.goto(radarPath(locale,'notifications'));
        const card=page.getByTestId('notification');await expect(card).toHaveCount(1);await expect(card).toContainText(locale==='de'?'Bestätigte Testnachricht':'Confirmed synthetic update');
        for (const company of f.companies) await expect(card.getByRole('link',{name:company.name,exact:true})).toBeVisible();
        await card.getByRole('button',{name:t.read,exact:true}).focus();await page.keyboard.press('Enter');await expect(card.getByRole('button',{name:t.unread,exact:true})).toBeFocused();
        await expect.poll(()=>messages(f.email).length,{timeout:15000}).toBe(1);
        const body=messages(f.email)[0].Text;expect(body.includes('private editorial note')).toBe(false);expect(body.includes('/'+locale+'/')).toBe(true);
        const link=body.split(/\s+/).find(v=>v.includes('#token='))!;expect(Boolean(link)).toBe(true);
        await page.screenshot({path:info.outputPath(`${locale}-inbox.png`)});
        await card.getByRole('link',{name:t.current+' →',exact:true}).click();await expect(page.locator('[id^="event-"]')).toContainText(locale==='de'?'Bestätigte Testnachricht':'Confirmed synthetic update');expect(page.url().includes('token=')).toBe(false);
        const anonymous=await browser.newContext(),plain=await anonymous.newPage();await plain.goto(link);
        await expect(plain.getByRole('button',{name:t.confirm,exact:true})).toBeVisible();expect(shell(`from apps.accounts.models import Watch;print(Watch.objects.filter(user__email='${f.email}',events=True).count())`)).toBe('2');
        expect(plain.url().includes('token=')).toBe(false);await plain.getByRole('button',{name:t.confirm,exact:true}).click();await expect(plain.getByRole('heading',{name:t.done,exact:true})).toBeVisible();
        expect(shell(`from apps.accounts.models import Watch;print(Watch.objects.filter(user__email='${f.email}',events=True).count())`)).toBe('0');await plain.screenshot({path:info.outputPath(`${locale}-unsubscribe.png`)});await anonymous.close();
        confirm(f);await page.goto(radarPath(locale,'notifications'));await expect(page.getByTestId('notification')).toHaveCount(2);expect(messages(f.email).length).toBe(1);
      }finally{cleanup(f);}
    });
    test(`${locale}: deleting queued news cancels it; worker restart cannot resurrect it`,async({page})=>{
      const f=setup(locale);
      try {
        await login(page,locale,f.email);expect((await api(page,`/api/v1/watches/${f.companies[0].id}/`,'PUT',{events:true})).status()).toBe(200);
        service('stop','worker-news');confirm(f);await page.goto(radarPath(locale,'notifications'));const card=page.getByTestId('notification');await expect(card).toContainText(t.states.queued);
        await card.getByRole('button',{name:t.remove,exact:true}).click();await card.getByRole('button',{name:t.confirmRemove,exact:true}).click();await expect(page.getByText(t.empty,{exact:true})).toBeVisible();
        service('up','worker-news');expect(shell(`from apps.notifications.models import Delivery;print(Delivery.objects.get(owner__email='${f.email}',kind='news').state)`)).toBe('cancelled');expect(messages(f.email).length).toBe(0);
      }finally{service('up','worker-news');cleanup(f);}
    });
  }
  if (!down) test('committed news and auth intents survive actual broker and Mailpit failure',async({page},info)=>{
    test.skip(info.project.name==='mobile','Shared transport recovery is exercised once; mobile UI is separate');test.setTimeout(240000);
    const f=setup('en');
    try {
      await login(page,'en',f.email);await api(page,`/api/v1/watches/${f.companies[0].id}/`,'PUT',{events:true});
      service('stop','beat');service('stop','valkey');confirm(f);
      expect(shell(`from apps.notifications.models import Delivery;print(Delivery.objects.get(owner__email='${f.email}',kind='news').state)`)).toBe('queued');
      await page.goto(radarPath('en','notifications'));await expect(page.getByTestId('notification')).toContainText(notificationMessages('en').states.queued);expect(messages(f.email).length).toBe(0);
      service('up','valkey');expect(messages(f.email).length).toBe(0);service('up','beat');await expect.poll(()=>messages(f.email).length,{timeout:70000,intervals:[1000,3000,5000]}).toBe(1);
      service('stop','mailpit');
      const reply=await api(page,'/_allauth/browser/v1/auth/password/request','POST',{email:f.email});expect(reply.status()).toBe(200);
      expect(Number(shell(`from apps.notifications.models import Delivery;print(Delivery.objects.filter(owner__email='${f.email}',kind='auth').count())`))).toBeGreaterThan(0);
      service('up','mailpit');
      await expect.poll(()=>messages(f.email).filter(m=>m.Text.includes('#key=')).length,{timeout:100000,intervals:[1000,3000,5000]}).toBe(1);
      await page.goto(radarPath('en','notifications'));await expect(page.getByTestId('notification')).toContainText(notificationMessages('en').states.accepted);
    }finally{service('up','valkey');service('up','beat');service('up','mailpit');cleanup(f);}
  });
  if (!down) test('SMTP acceptance with lost replies has one bounded retry and stable Message-ID',async({page},info)=>{
    test.skip(info.project.name==='mobile','Shared SMTP protocol exercised once; mobile inbox is separate');test.setTimeout(180000);
    const f=setup('en');
    try {
      await login(page,'en',f.email);await api(page,`/api/v1/watches/${f.companies[0].id}/`,'PUT',{events:true});service('stop','worker-news');confirm(f);confirm(f);
      shell("import urllib.request;urllib.request.urlopen(urllib.request.Request('http://smtp-fault:8026/drop/2',method='POST')).read()");service('up','worker-news');
      const states=()=>JSON.parse(shell(`import json;from apps.notifications.models import Delivery;print(json.dumps(list(Delivery.objects.filter(owner__email='${f.email}',kind='news').order_by('id').values_list('state',flat=True))))`)) as string[];
      await expect.poll(states,{timeout:15000}).toEqual(['retry','retry']);expect(messages(f.email).length).toBe(2);
      expect(states()).toEqual(['retry','retry']);expect(messages(f.email).length).toBe(2);
      shell("import urllib.request;urllib.request.urlopen(urllib.request.Request('http://smtp-fault:8026/drop/1',method='POST')).read()");
      await expect.poll(()=>states().sort(),{timeout:100000,intervals:[1000,3000,5000]}).toEqual(['accepted','unknown']);
      expect(messages(f.email).length).toBe(4);const ids=messages(f.email).map(m=>m.MessageID);expect(new Set(ids).size).toBe(2);
      shell(`from apps.notifications.models import Delivery;from apps.notifications.tasks import send_news;[send_news.delay(str(x)) for x in Delivery.objects.filter(owner__email='${f.email}',kind='news').values_list('pk',flat=True)]`);
      await page.goto(radarPath('en','notifications'));await expect(page.getByText(notificationMessages('en').duplicate,{exact:true})).toHaveCount(2);
      await page.screenshot({path:info.outputPath('smtp-unknown.png')});expect(messages(f.email).length).toBe(4);
    }finally{shell("import urllib.request;urllib.request.urlopen(urllib.request.Request('http://smtp-fault:8026/drop/0',method='POST')).read()");service('up','worker-news');cleanup(f);}
  });
}
