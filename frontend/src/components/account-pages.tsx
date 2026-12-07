import { createHash } from 'node:crypto';
import type { Metadata } from 'next';
import Link from 'next/link';
import { notFound, redirect } from 'next/navigation';
import { AccountError, type Me, type Saved, type SavedPage, type WatchPage, type NoticePage } from '../lib/api/accounts';
import { accountRead } from '../lib/account-server';
import { alternates } from '../lib/catalogue';
import { isLocale, type Locale } from '../lib/i18n';
import { accountMessages, accountPath, radarPath, safeReturn, type AuthPageKind } from '../lib/i18n/accounts';
import { CatalogueFrame, Unavailable } from './catalogue';
import { AccountForm } from './account-form';
import { RadarClient } from './radar-client';

export type AccountRouteProps = { params: Promise<{ locale: string; action?: string; parts?: string[] }>; searchParams: Promise<Record<string, string | string[] | undefined>> };
function kindFor(action: string | undefined, locale: Locale) {
  return (['login', 'signup', 'verify', 'reset'] as AuthPageKind[]).find(kind => accountPath(locale, kind).split('/').at(-2) === action);
}
export async function authMetadata(props: AccountRouteProps, locale: Locale): Promise<Metadata> {
  const params = await props.params, kind = kindFor(params.action, locale);
  if (params.locale !== locale || !kind) notFound();
  return { title: `${accountMessages(locale)[kind]} | AnspruchRadar`, alternates: alternates(locale, { de: accountPath('de', kind), en: accountPath('en', kind) }) };
}
export async function AuthPage(props: AccountRouteProps, locale: Locale) {
  if (process.env.ACCOUNTS_ENABLED !== '1') notFound();
  const params = await props.params, kind = kindFor(params.action, locale);
  if (params.locale !== locale || !kind) notFound();
  const t = accountMessages(locale), query = await props.searchParams;
  return <CatalogueFrame locale={locale} paths={{ de: accountPath('de', kind), en: accountPath('en', kind) }}>
    <h1>{t[kind]}</h1><p className="lead">{t.authIntro}</p>{process.env.PUBLIC_MODE !== '1' && <p className="muted">{t.synthetic}</p>}
    <noscript><p className="notice">{t.noJs}</p><Link href={`/${locale}/`}>AnspruchRadar →</Link></noscript>
    <AccountForm locale={locale} kind={kind} returnTo={safeReturn(typeof query.next === 'string' ? query.next : null, locale)} />
  </CatalogueFrame>;
}

export async function RadarPage(props: AccountRouteProps) {
  if (process.env.ACCOUNTS_ENABLED !== '1') notFound();
  const params = await props.params;
  if (!isLocale(params.locale)) notFound();
  const locale = params.locale, t = accountMessages(locale), parts = params.parts ?? [];
  let section: 'companies' | 'checks' | 'settings' | 'notifications' = 'companies';
  if (parts[0] === (locale === 'de' ? 'pruefungen' : 'checks')) section = 'checks';
  else if (parts[0] === (locale === 'de' ? 'einstellungen' : 'settings')) section = 'settings';
  else if (parts[0] === (locale === 'de' ? 'mitteilungen' : 'notifications')) section = 'notifications';
  else if (parts.length) notFound();
  if (parts.length > (section === 'checks' ? 2 : 1) || parts[1] && !/^[a-f0-9-]{36}$/.test(parts[1])) notFound();
  const id = section === 'checks' ? parts[1] : undefined, path = radarPath(locale, section, id);
  let me: Me, initial: Saved | SavedPage | WatchPage | NoticePage | null = null;
  try {
    me = await accountRead<Me>('preferences/', locale);
    initial = section === 'companies' ? await accountRead<WatchPage>('watches/', locale) : section === 'checks' ? await accountRead<Saved | SavedPage>(`saved-checks/${id ? id + '/' : ''}`, locale) : section === 'notifications' ? await accountRead<NoticePage>('notifications/', locale) : null;
  } catch (error) {
    if (!(error instanceof AccountError)) throw error;
    if (error.status === 401 || error.status === 403) redirect(accountPath(locale, error.status === 401 ? 'login' : 'verify') + '?next=' + encodeURIComponent(path));
    if (error.status === 404) notFound();
    return <CatalogueFrame locale={locale}><Unavailable locale={locale} retry={path} /></CatalogueFrame>;
  }
  // A refreshed server snapshot must replace the client's local Radar state.
  const snapshot = createHash('sha256').update(JSON.stringify({ me, initial })).digest('hex');
  return <CatalogueFrame locale={locale} paths={{ de: radarPath('de', section, id), en: radarPath('en', section, id) }}>
    <h1>{t.radar}</h1><nav className="radar-tabs" aria-label={t.radar}>{(['companies', 'checks', 'notifications', 'settings'] as const).map(item => <Link key={item} href={radarPath(locale, item)} aria-current={item === section ? 'page' : undefined}>{t[item]}</Link>)}</nav>
    <noscript><p className="notice">{t.noJs}</p></noscript>
    <RadarClient key={`${locale}:${section}:${id ?? ''}:${snapshot}`} locale={locale} section={section} initialMe={me} initial={initial} />
  </CatalogueFrame>;
}
