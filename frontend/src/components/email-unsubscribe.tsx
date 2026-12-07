"use client";
import { useEffect, useRef, useState, useSyncExternalStore } from 'react';
import Link from 'next/link';
import type { Locale } from '../lib/i18n';
import { AccountError, accountError, privateRequest, type Unsubscribe } from '../lib/api/accounts';
import { notificationMessages } from '../lib/i18n/notifications';
import { accountMessages, radarPath } from '../lib/i18n/accounts';
import { useAccountSession } from './account-session';

export function EmailUnsubscribe({ locale }: { locale: Locale }) {
  const ready = useSyncExternalStore(() => () => {}, () => true, () => false);
  return ready ? <UnsubscribeContent locale={locale} /> : null;
}
function UnsubscribeContent({ locale }: { locale: Locale }) {
  const t = notificationMessages(locale), a = accountMessages(locale), { store, mailToken } = useAccountSession();
  const [preview, setPreview] = useState<Unsubscribe | null>(null), [error, setError] = useState(''), [busy, setBusy] = useState(false), [attempt, setAttempt] = useState(0), [done, setDone] = useState(false);
  const controller = useRef<AbortController | null>(null), generation = useRef(0), heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { const token = new URLSearchParams(location.hash.slice(1)).get('token'); if (token) { history.replaceState(null, '', location.pathname); store.mailToken(token); } }, [store]);
  useEffect(() => {
    const requests = generation, abort = new AbortController(), request = ++generation.current; controller.current = abort;
    if (mailToken) void privateRequest('email-unsubscribe/', locale, { signal: abort.signal }).then(() => privateRequest<Unsubscribe>('email-unsubscribe/', locale, { method: 'POST', body: { token: mailToken, confirm: false }, signal: abort.signal })).then(value => { if (generation.current === request && !abort.signal.aborted) { setPreview(value); setError(''); } }).catch(caught => { if (!abort.signal.aborted) setError(caught instanceof AccountError && caught.status === 404 ? t.invalid : accountError(caught, locale)); });
    return () => { requests.current++; abort.abort(); };
  }, [mailToken, locale, store, attempt, t.invalid]);
  async function confirm() {
    if (!mailToken || !preview) return;
    const abort = new AbortController(); controller.current?.abort(); controller.current = abort; const request = ++generation.current; setBusy(true); setError('');
    try { await privateRequest('email-unsubscribe/', locale, { method: 'POST', body: { token: mailToken, confirm: true }, signal: abort.signal }); if (generation.current === request && !abort.signal.aborted) { setDone(true); store.mailToken(null); heading.current?.focus(); } }
    catch (caught) { if (!abort.signal.aborted) setError(caught instanceof AccountError && caught.status === 404 ? t.invalid : accountError(caught, locale)); }
    finally { if (generation.current === request) setBusy(false); }
  }
  return <section className="account-form" aria-busy={busy}><h2 ref={heading} tabIndex={-1}>{done ? t.done : t.unsubscribe}</h2>
    {error && <p className="notice" role="alert">{error}</p>}
    {!done && (mailToken ? preview ? <><ul>{preview.targets.map((target, index) => <li key={index}>{target.company}: {[target.events && a.events, target.reminders && a.reminders].filter(Boolean).join(' · ')}</li>)}</ul><button type="button" disabled={busy} onClick={() => void confirm()}>{t.confirm}</button></> : !error && <p role="status">{t.loading}</p> : <p>{t.invalid}</p>)}
    {error && <button type="button" onClick={() => setAttempt(value => value+1)}>{t.retry}</button>}
    {!done && <button type="button" disabled={busy} onClick={() => { controller.current?.abort(); generation.current++; store.mailToken(null); setPreview(null); }}>{t.cancel}</button>}
    <Link href={radarPath(locale)}>{t.settings} →</Link>
  </section>;
}
