import 'server-only';
import { headers } from 'next/headers';
import { AccountError } from './api/accounts';
import type { Locale } from './i18n';
import { backendHeaders } from './backend-server';

export async function accountRead<T>(path: string, locale: Locale): Promise<T> {
  const url = new URL(`/api/v1/${path}${path.includes('?') ? '&' : '?'}locale=${locale}`, process.env.BACKEND_INTERNAL_URL ?? 'http://localhost:8000');
  let response: Response;
  // RequestCookies.toString() percent-encodes signed Django cookie separators.
  // Preserve the incoming wire value so SSR sees the same consent as the browser.
  try { response = await fetch(url, { cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(4000), headers: backendHeaders({ Cookie: (await headers()).get('cookie') ?? '' }) }); }
  catch { throw new AccountError(503); }
  if (!response.ok) throw new AccountError([400, 401, 403, 404].includes(response.status) ? response.status : 503);
  try { return await response.json() as T; } catch { throw new AccountError(503); }
}
