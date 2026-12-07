"use client";
import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import type { Locale } from '../lib/i18n';
import { accountError, privateRequest, type Notice, type NoticePage } from '../lib/api/accounts';
import { notificationMessages } from '../lib/i18n/notifications';
import { useAccountSession } from './account-session';

export function NotificationList({ locale, initial, owner }: { locale: Locale; initial: NoticePage; owner: string }) {
  const t = notificationMessages(locale), { store } = useAccountSession();
  const [data, setData] = useState(initial), [busy, setBusy] = useState(false), [error, setError] = useState(''), [notice, setNotice] = useState(''), [removing, setRemoving] = useState<string | null>(null);
  const generation = useRef(0), controller = useRef<AbortController | null>(null), alert = useRef<HTMLParagraphElement>(null), status = useRef<HTMLParagraphElement>(null);
  const readFocus = useRef<HTMLButtonElement | null>(null);
  useEffect(() => { const requests = generation; return () => { requests.current++; controller.current?.abort(); }; }, []);
  useEffect(() => { if (error) alert.current?.focus(); }, [error]);
  useEffect(() => { if (notice) status.current?.focus(); }, [notice]);
  useEffect(() => { if (!busy && readFocus.current) { const target = readFocus.current; readFocus.current = null; if (!error && target.isConnected) target.focus(); } }, [busy, error]);
  async function run(path: string, method = 'GET', body?: unknown, mode: 'more' | 'read' | 'delete' = 'more', id?: string) {
    controller.current?.abort(); const abort = new AbortController(); controller.current = abort; const request = ++generation.current;
    setBusy(true); setError(''); setNotice('');
    try {
      const value = await privateRequest<NoticePage | Notice>(path, locale, { method, body, signal: abort.signal });
      if (abort.signal.aborted || request !== generation.current || store.snapshot().me?.id !== owner) return;
      if (mode === 'delete') { setData({ ...data, results: data.results.filter(row => row.id !== id) }); setRemoving(null); setNotice(t.removed); }
      else if (mode === 'read') setData({ ...data, results: data.results.map(row => row.id === id ? value as Notice : row) });
      else { const page = value as NoticePage; setData({ ...page, results: [...data.results, ...page.results] }); }
    } catch (caught) { if (!abort.signal.aborted && request === generation.current) setError(accountError(caught, locale)); }
    finally { if (request === generation.current) setBusy(false); }
  }
  return <section aria-busy={busy}><h2>{t.title}</h2>{error && <p className="notice" role="alert" tabIndex={-1} ref={alert}>{error}</p>}{notice && <p role="status" tabIndex={-1} ref={status}>{notice}</p>}
    {!data.results.length && <p className="empty-state">{t.empty}</p>}
    {data.results.map(row => <article className="saved-card" key={row.id} data-testid="notification">
      <p className="eyebrow">{t.confirmed} · <time dateTime={row.confirmed_date}>{new Intl.DateTimeFormat(locale, {dateStyle:'medium',timeZone:'Europe/Berlin'}).format(new Date(row.confirmed_date+'T12:00:00Z'))}</time></p><h3>{row.title}</h3><p>{row.summary}</p>
      <ul>{row.companies.map(company => <li key={company.id}><Link href={company.paths[locale]}>{company.name}</Link></li>)}</ul>
      <p>{t.states[row.email_state as keyof typeof t.states] ?? t.states.unknown}</p>{row.possible_duplicate && <p className="notice">{t.duplicate}</p>}
      {row.withdrawn && <p className="notice">{t.withdrawn}</p>}{row.stale && <p className="notice">{t.stale}</p>}
      {row.changed && <p className="notice">{t.changed}</p>}
      {row.deadlines.map((deadline, index) => <p key={index}>{t.deadline}: {deadline.action} · {deadline.date ?? new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeStyle: 'short', timeZone: deadline.timezone }).format(new Date(deadline.instant!))}{deadline.precision === 'date' && <> · {t.dateOnly}</>}</p>)}
      <ul>{row.sources.map(source => <li key={source.url}><a href={source.url} rel="noreferrer">{source.publisher || t.source} ↗</a></li>)}</ul>
      {row.case_available && <Link href={row.paths[locale]}>{t.current} →</Link>}
      <div className="wizard-controls"><button type="button" disabled={busy} onClick={event => { readFocus.current = event.currentTarget; void run(`notifications/${row.id}/`, 'PATCH', { read: !row.read }, 'read', row.id); }}>{row.read ? t.unread : t.read}</button><button type="button" disabled={busy} onClick={() => setRemoving(row.id)}>{t.remove}</button>
        {removing === row.id && <><button type="button" disabled={busy} onClick={() => void run(`notifications/${row.id}/`, 'DELETE', undefined, 'delete', row.id)}>{t.confirmRemove}</button><button type="button" onClick={() => setRemoving(null)}>{t.cancel}</button></>}
      </div>
    </article>)}
    {data.next && <button type="button" disabled={busy} onClick={() => void run(`notifications/?cursor=${encodeURIComponent(data.next!)}`)}>{t.more}</button>}
  </section>;
}
