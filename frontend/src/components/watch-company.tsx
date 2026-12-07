"use client";
import { useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { useRouter } from 'next/navigation';
import type { Locale } from '../lib/i18n';
import { accountMessages, accountPath, radarPath } from '../lib/i18n/accounts';
import { accountError, privateRequest } from '../lib/api/accounts';
import { useAccountSession } from './account-session';
export function WatchCompany({ id, locale }: { id: string; locale: Locale }) {
  const ready = useSyncExternalStore(() => () => {}, () => true, () => false);
  return ready ? <WatchContent id={id} locale={locale} /> : null;
}
function WatchContent({ id, locale }: { id: string; locale: Locale }) {
  const { enabled, store } = useAccountSession(), t = accountMessages(locale), router = useRouter();
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const active = useRef(true), controller = useRef<AbortController | null>(null);
  useEffect(() => { active.current = true; return () => { active.current = false; controller.current?.abort(); }; }, []);
  if (!enabled) return null;
  async function save() {
    setBusy(true); setError('');
    try {
      const actor = store.snapshot().me?.id;
      const me = await store.reload(locale);
      if (!active.current || actor && actor !== me?.id) return;
      if (!me) { router.push(accountPath(locale, 'login') + '?next=' + encodeURIComponent(location.pathname)); return; }
      const abort = new AbortController(); controller.current = abort;
      await privateRequest(`watches/${id}/`, locale, { method: 'PUT', body: {}, signal: abort.signal }); if (active.current && store.snapshot().me?.id === me.id) router.push(radarPath(locale));
    } catch (caught) { if (active.current) setError(accountError(caught, locale)); } finally { if (active.current) setBusy(false); }
  }
  return <div className="save-check"><button type="button" disabled={busy} onClick={() => void save()}>{t.saveCompany}</button>{error && <p role="alert">{error}</p>}</div>;
}
