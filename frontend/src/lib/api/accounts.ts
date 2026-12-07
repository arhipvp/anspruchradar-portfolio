import type { components } from './schema';
import type { components as AuthComponents } from './auth-schema';
import type { Locale } from '../i18n';
import { accountMessages } from '../i18n/accounts';

type S = components['schemas'];
export type Me = S['PreferenceDTO'];
export type Saved = S['SavedDTO'];
export type SavedMeta = S['SavedMeta'];
export type SavedPage = S['SavedPage'];
export type Watch = S['WatchDTO'];
export type WatchPage = S['WatchPage'];
export type Notice = S['NotificationDTO'];
export type NoticePage = S['NotificationPage'];
export type Unsubscribe = S['UnsubscribeDTO'];
export type Closure = S['ClosureDTO'];
export type SaveInput = S['SavedInput'];
export type Recheck = S['RecheckDTO'];
export type AuthReply = { status: number; meta?: { is_authenticated?: boolean }; data?: { flows?: AuthComponents['schemas']['AuthenticationResponse']['data']['flows']; user?: { id?: string; email?: string } }; errors?: { code?: string; param?: string; message?: string }[]; code?: string };
export class AccountError extends Error { constructor(public status: number, public code = 'SERVICE_UNAVAILABLE') { super(code); } }
export const csrf = () => typeof document === 'undefined' ? '' : document.cookie.split('; ').find(row => row.startsWith('csrftoken='))?.slice(10) ?? '';
export const ACCOUNT_DECLARATION_VERSION = 'anspruchradar-terms-2026-11-01-v2';
export async function authRequest(path: string, locale: Locale, method = 'GET', body?: unknown, signal?: AbortSignal, declaration = false): Promise<AuthReply> {
  if (method !== 'GET' && !csrf()) await authRequest('config', locale, 'GET', undefined, signal);
  let response: Response;
  try { response = await fetch(`/_allauth/browser/v1/${path}`, { method, credentials: 'same-origin', cache: 'no-store', redirect: 'error', signal: signal ?? AbortSignal.timeout(8000),
    headers: { 'Accept-Language': locale, ...(method === 'GET' ? {} : { 'Content-Type': 'application/json', 'X-CSRFToken': csrf() }), ...(path === 'auth/signup' && declaration ? { 'X-AnspruchRadar-Declaration': ACCOUNT_DECLARATION_VERSION } : {}) }, ...(body === undefined ? {} : { body: JSON.stringify(body) }) }); }
  catch { throw new AccountError(503); }
  let data: AuthReply;
  try { data = await response.json(); } catch { throw new AccountError(503); }
  if (!response.ok && response.status !== 401) throw new AccountError(response.status, data.code ?? data.errors?.[0]?.code ?? 'INVALID_REQUEST');
  if (method !== 'GET' && ['auth/login', 'auth/signup', 'auth/session', 'auth/email/verify', 'auth/password/reset', 'account/password/change'].includes(path) && typeof window !== 'undefined') window.dispatchEvent(new Event('anspruchradar-auth'));
  return data;
}
export async function privateRequest<T>(path: string, locale: Locale, options: { method?: string; body?: unknown; signal?: AbortSignal; headers?: Record<string, string> } = {}): Promise<T> {
  const method = options.method ?? 'GET';
  if (method !== 'GET' && !csrf()) await authRequest('config', locale, 'GET', undefined, options.signal);
  let response: Response;
  try { response = await fetch(`/api/v1/${path}${path.includes('?') ? '&' : '?'}locale=${locale}`, { method, credentials: 'same-origin', cache: 'no-store', redirect: 'error', signal: options.signal ?? AbortSignal.timeout(8000),
    headers: { ...(method === 'GET' ? {} : { 'Content-Type': 'application/json', 'X-CSRFToken': csrf() }), ...options.headers }, ...(options.body === undefined ? {} : { body: JSON.stringify(options.body) }) }); }
  catch { throw new AccountError(503); }
  if (response.status === 204) return undefined as T;
  let data;
  try { data = await response.json(); } catch { throw new AccountError(503); }
  if (!response.ok) throw new AccountError(response.status, data.code);
  return data as T;
}
export function accountError(error: unknown, locale: Locale) {
  const t = accountMessages(locale);
  if (!(error instanceof AccountError)) return t.error;
  return error.status === 409 ? error.code === 'RULESET_CHANGED' ? t.rules : t.conflict : error.status === 403 ? t.security : error.status === 429 ? t.rate : error.status === 404 ? t.notFound : error.status === 400 ? t.invalid : t.error;
}
