"use client";
import { useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { AccountError, accountError, csrf } from '../lib/api/accounts';
import type { Locale } from '../lib/i18n';
import { privacyMessages } from '../lib/i18n/privacy';

export function SignalForm({ locale }: { locale: Locale }) {
  const ready = useSyncExternalStore(() => () => {}, () => true, () => false);
  return ready ? <SignalContent locale={locale} /> : null;
}
function SignalContent({ locale }: { locale: Locale }) {
  const t = privacyMessages(locale);
  const [url, setUrl] = useState(''), [description, setDescription] = useState(''), [busy, setBusy] = useState(false), [error, setError] = useState(''), [done, setDone] = useState(false);
  const controller = useRef<AbortController | null>(null), generation = useRef(0), key = useRef<string | null>(null), alert = useRef<HTMLParagraphElement>(null), status = useRef<HTMLParagraphElement>(null);
  useEffect(() => { const requests = generation; return () => { requests.current++; controller.current?.abort(); }; }, []);
  useEffect(() => { if (error) alert.current?.focus(); }, [error]);
  useEffect(() => { if (done) status.current?.focus(); }, [done]);
  async function submit() {
    if (busy) return;
    const abort = new AbortController(), request = ++generation.current; controller.current?.abort(); controller.current = abort;
    setBusy(true); setError(''); key.current ??= crypto.randomUUID();
    try {
      const path = `/api/v1/editorial-signals/?locale=${locale}`;
      const first = await fetch(path, { cache: 'no-store', credentials: 'same-origin', redirect: 'error', signal: abort.signal });
      if (!first.ok) throw new AccountError(first.status);
      const response = await fetch(path, { method: 'POST', credentials: 'same-origin', cache: 'no-store', redirect: 'error', signal: abort.signal, headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf(), 'Idempotency-Key': key.current }, body: JSON.stringify({ url, description }) });
      const value = await response.json();
      if (!response.ok) throw new AccountError(response.status, value.code);
      if (value.accepted !== true) throw new AccountError(503);
      if (request === generation.current && !abort.signal.aborted) { setDone(true); setUrl(''); setDescription(''); key.current = null; }
    } catch (caught) { if (request === generation.current && !abort.signal.aborted) setError(caught instanceof AccountError && caught.status === 429 ? t.rate : caught instanceof AccountError && caught.status === 400 ? t.invalid : accountError(caught, locale)); }
    finally { if (request === generation.current) setBusy(false); }
  }
  return <section className="account-form" aria-busy={busy}>{error && <p role="alert" tabIndex={-1} ref={alert}>{error}</p>}
    {done ? <p role="status" tabIndex={-1} ref={status}>{t.accepted}</p> : <form method="post" onSubmit={event => { event.preventDefault(); void submit(); }}><fieldset disabled={busy}>
      <label>{t.url}<input type="url" inputMode="url" maxLength={2000} required value={url} onChange={event => { setUrl(event.target.value); key.current = null; }} /></label>
      <label>{t.description}<textarea rows={6} maxLength={2000} required value={description} onChange={event => { setDescription(event.target.value); key.current = null; }} /></label>
      <p>{t.limits}</p><button type="submit">{t.submit}</button>
    </fieldset></form>}
  </section>;
}
