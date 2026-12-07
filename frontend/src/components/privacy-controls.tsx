"use client";
import { useEffect, useRef, useState } from 'react';
import { AccountError, accountError, authRequest, csrf, privateRequest, type Me, type Closure } from '../lib/api/accounts';
import type { Locale } from '../lib/i18n';
import { privacyMessages } from '../lib/i18n/privacy';
import { useAccountSession } from './account-session';

export function PrivacyControls({ locale, me, onClosed }: { locale: Locale; me: Me; onClosed: (due: string) => void }) {
  const t = privacyMessages(locale), { store } = useAccountSession();
  const [confirm, setConfirm] = useState(false), [checked, setChecked] = useState(false), [busy, setBusy] = useState(false), [error, setError] = useState(''), [notice, setNotice] = useState('');
  const controller = useRef<AbortController | null>(null), generation = useRef(0), key = useRef<string | null>(null), alert = useRef<HTMLParagraphElement>(null), status = useRef<HTMLParagraphElement>(null);
  const choice = useRef<HTMLInputElement>(null), closeButton = useRef<HTMLButtonElement>(null), wasConfirming = useRef(false);
  useEffect(() => { const requests = generation; return () => { requests.current++; controller.current?.abort(); }; }, []);
  useEffect(() => { if (error) alert.current?.focus(); }, [error]);
  useEffect(() => { if (notice) status.current?.focus(); }, [notice]);
  useEffect(() => { if (confirm) { wasConfirming.current = true; choice.current?.focus(); } else if (wasConfirming.current) { closeButton.current?.focus(); wasConfirming.current = false; } }, [confirm]);
  async function run(close: boolean) {
    if (busy || close && !checked) return;
    const request = ++generation.current, abort = new AbortController(); controller.current?.abort(); controller.current = abort;
    setBusy(true); setError(''); setNotice('');
    try {
      if (close) {
        key.current ??= crypto.randomUUID();
        const value = await privateRequest<Closure>('account/close/', locale, { method: 'POST', body: { confirm: true, expected_owner_id: me.id }, headers: { 'Idempotency-Key': key.current }, signal: abort.signal });
        if (!value.access_revoked || !Number.isFinite(Date.parse(value.due_at))) throw new AccountError(503);
        if (request === generation.current && !abort.signal.aborted && store.snapshot().me?.id === me.id) onClosed(value.due_at);
      } else {
        if (!csrf()) await authRequest('config', locale, 'GET', undefined, abort.signal);
        const response = await fetch(`/api/v1/account/export/?locale=${locale}`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf() }, body: '{}', credentials: 'same-origin', cache: 'no-store', redirect: 'error', signal: abort.signal });
        if (!response.ok) { const value = await response.json(); throw new AccountError(response.status, value.code); }
        const blob = await response.blob(), content = JSON.parse(await blob.text());
        if (content.schema_version !== 1 || content.account?.id !== me.id || !Array.isArray(content.saved_checks) || !Array.isArray(content.notifications)) throw new AccountError(503);
        if (request !== generation.current || abort.signal.aborted || store.snapshot().me?.id !== me.id) return;
        const url = URL.createObjectURL(blob), anchor = document.createElement('a');
        anchor.href = url; anchor.download = 'anspruchradar-data.json'; anchor.click(); setTimeout(() => URL.revokeObjectURL(url), 1000); setNotice(t.downloaded);
      }
    } catch (caught) {
      if (request === generation.current && !abort.signal.aborted) setError(caught instanceof AccountError && caught.code === 'ACCOUNT_CHANGED' ? t.changed : caught instanceof AccountError && caught.code === 'REAUTHENTICATION_REQUIRED' ? t.reauth : caught instanceof AccountError && caught.code === 'EDITORIAL_ACCOUNT_REQUIRES_OPERATOR' ? t.editorial : accountError(caught, locale));
    } finally { if (request === generation.current) setBusy(false); }
  }
  return <section aria-busy={busy}><h3>{t.title}</h3><p>{t.intro}</p>
    {error && <p role="alert" tabIndex={-1} ref={alert}>{error}</p>}{notice && <p role="status" tabIndex={-1} ref={status}>{notice}</p>}
    <div className="wizard-controls"><button type="button" disabled={busy} onClick={() => void run(false)}>{t.export}</button>{!me.is_staff && !confirm && <button ref={closeButton} type="button" disabled={busy} onClick={() => setConfirm(true)}>{t.close}</button>}</div>
    {me.is_staff ? <p>{t.editorial}</p> : confirm && <form method="post" onSubmit={event => { event.preventDefault(); void run(true); }}><fieldset disabled={busy}><label className="check-label"><input ref={choice} type="checkbox" checked={checked} onChange={event => setChecked(event.target.checked)} required />{t.confirm}</label><p>{t.warning}</p><div className="wizard-controls"><button type="submit" disabled={!checked}>{t.confirmButton}</button><button type="button" onClick={() => { setConfirm(false); setChecked(false); }}>{t.cancel}</button></div></fieldset></form>}
  </section>;
}
