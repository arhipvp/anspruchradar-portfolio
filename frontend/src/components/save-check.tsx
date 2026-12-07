"use client";
import { useRouter } from 'next/navigation';
import { useEffect, useRef, useState } from 'react';
import { accountMessages, accountPath, radarPath } from '../lib/i18n/accounts';
import type { Locale } from '../lib/i18n';
import type { SaveInput } from '../lib/api/accounts';
import { accountError } from '../lib/api/accounts';
import { useAccountSession } from './account-session';

export function SaveCheck({ locale, input, disabled = false, completed }: { locale: Locale; input: () => SaveInput; disabled?: boolean; completed: boolean }) {
  const { store, enabled, source } = useAccountSession(), router = useRouter(), t = accountMessages(locale);
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const active = useRef(true);
  useEffect(() => { active.current = true; return () => { active.current = false; }; }, []);
  if (!enabled) return null;
  async function start() {
    setBusy(true); setError('');
    try {
      const values = input();
      const actor = store.snapshot().me?.id;
      const me = await store.reload(locale);
      if (!active.current || actor && actor !== me?.id) return;
      store.pending({ input: values, requestId: crypto.randomUUID(), expires: Date.now() + 86400000, owner: me?.id ?? null, source: source?.definition_version === values.definition_version && (source.status === 'draft' || completed) ? source : null });
      router.push(me ? radarPath(locale, 'checks') : accountPath(locale, 'login') + '?next=' + encodeURIComponent(radarPath(locale, 'checks')));
    } catch (caught) { if (active.current) setError(accountError(caught, locale)); }
    finally { if (active.current) setBusy(false); }
  }
  return <div className="save-check">{error && <p className="notice" role="alert">{error}</p>}<button type="button" disabled={disabled || busy} onClick={() => void start()}>{t.save}</button><p className="muted">{t.savePrivacy}</p></div>;
}
