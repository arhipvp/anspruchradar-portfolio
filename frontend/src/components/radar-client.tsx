"use client";
import { useEffect, useRef, useState, useSyncExternalStore, useTransition, type FormEvent } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { AccountError, accountError, authRequest, csrf, privateRequest, type Me, type Saved, type SavedPage, type WatchPage, type Watch, type Recheck, type AuthReply } from '../lib/api/accounts';
import { requestCheck, type CheckResponse, type Question } from '../lib/api/checks';
import { requestDiscovery, type DiscoveryResponse, type DiscoveryQuestion } from '../lib/api/discovery';
import { accountMessages, accountPath, radarPath } from '../lib/i18n/accounts';
import { checkMessages } from '../lib/i18n/checks';
import { catalogueMessages, stateLabel } from '../lib/i18n/catalogue';
import type { Locale } from '../lib/i18n';
import { useAccountSession, type SaveIntent } from './account-session';
import { useCheckSession } from './check-session';
import { useDiscoverySession, type DiscoverySession } from './discovery-session';
import { NotificationList } from './notification-list';
import type { NoticePage } from '../lib/api/accounts';
import { PrivacyControls } from './privacy-controls';
import { privacyMessages } from '../lib/i18n/privacy';

type Props = { locale: Locale; section: 'companies' | 'checks' | 'settings' | 'notifications'; initialMe: Me; initial: Saved | SavedPage | WatchPage | NoticePage | null };
type Historical = CheckResponse | DiscoveryResponse;
function valueLabel(question: Question | DiscoveryQuestion, value: unknown, locale: Locale) {
  const t = accountMessages(locale), q = checkMessages(locale);
  const rows = [...question.options, ...('selected_options' in question ? question.selected_options : [])];
  if (value === null) return t.unknown;
  if (typeof value === 'boolean') return value ? q.yes : q.no;
  if (Array.isArray(value)) return value.length ? value.map(item => rows.find(option => option.value === item)?.label ?? String(item)).join(', ') : t.none;
  return rows.find(option => option.value === value)?.label ?? String(value);
}
function Answers({ response, locale }: { response: Historical; locale: Locale }) {
  return <dl className="transfer-values">{response.questions.filter(question => Object.hasOwn(response.canonical_answers, question.id)).map(question => <div key={question.id}><dt>{question.label}</dt><dd>{valueLabel(question, response.canonical_answers[question.id], locale)}</dd></div>)}</dl>;
}
function CandidateCurrent({ value, locale }: { value: unknown; locale: Locale }) {
  const t = accountMessages(locale), c = catalogueMessages(locale);
  const row = value && typeof value === 'object' ? value as Record<string, unknown> : {};
  return row.available ? <>{row.in_discovery === false && <p className="notice">{t.notInFinder}</p>}<p><strong>{t.currentState}</strong> · {c.freshness}: {stateLabel(c.freshStates, String(row.freshness))} · {c.process}: {stateLabel(c.processStates, String(row.process_status))} · {c.action}: {Array.isArray(row.action_states) ? row.action_states.map(value => stateLabel(c.actionStates, String(value))).join(' · ') : '—'}</p></> : <p className="notice">{t.unavailable}</p>;
}
export function RadarClient(props: Props) {
  const ready = useSyncExternalStore(() => () => {}, () => true, () => false);
  return ready ? <RadarContent {...props} /> : null;
}
function RadarContent({ locale, section, initialMe, initial }: Props) {
  const router = useRouter(), t = accountMessages(locale), { store, me, known, pending, expired } = useAccountSession();
  const [data, setData] = useState(initial), [requestBusy, setBusy] = useState(false), [error, setError] = useState('');
  const [refreshing, startRefresh] = useTransition(), busy = requestBusy || refreshing;
  const [closed, setClosed] = useState<{ owner: string; due: string } | null>(null);
  const closureHeading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { if (closed) closureHeading.current?.focus(); }, [closed]);
  const generation = useRef(0), controller = useRef<AbortController | null>(null), alert = useRef<HTMLDivElement>(null);
  useEffect(() => { const requests = generation; void store.reload(locale).catch(caught => setError(accountError(caught, locale))); return () => { requests.current++; controller.current?.abort(); }; }, [store, locale]);
  useEffect(() => { if (error) alert.current?.focus(); }, [error]);
  async function run<T>(operation: (signal: AbortSignal) => Promise<T>, apply: (value: T) => void) {
    controller.current?.abort(); const abort = new AbortController(); controller.current = abort;
    const request = ++generation.current; setBusy(true); setError('');
    try { const value = await operation(abort.signal); if (request === generation.current && !abort.signal.aborted && store.snapshot().me?.id === initialMe.id) apply(value); }
    catch (caught) { if (request === generation.current && !abort.signal.aborted) setError(accountError(caught, locale)); }
    finally { if (request === generation.current) setBusy(false); }
  }
  if (closed?.owner === initialMe.id) { const p = privacyMessages(locale); return <section role="status"><h2 tabIndex={-1} ref={closureHeading}>{p.closed}</h2><p>{p.due}: {new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeStyle: 'short', timeZone: 'Europe/Berlin' }).format(new Date(closed.due))}</p><p>{p.warning}</p><Link href={`/${locale}/`}>{p.home} →</Link></section>; }
  // The SSR owner is known before the browser session store finishes loading.
  // Mount interactive records only after that store verifies the same owner.
  if (!known) return <section aria-busy={!error}>
    {error ? <div role="alert" tabIndex={-1} ref={alert}><p>{error}</p><button type="button" onClick={() => { setError(''); void store.reload(locale).catch(caught => setError(accountError(caught, locale))); }}>{t.retry}</button></div> : <p role="status">{checkMessages(locale).loading}</p>}
  </section>;
  if (known && me?.id !== initialMe.id) return <Link href={accountPath(locale, 'login')}>{t.login} →</Link>;
  const watchPage = section === 'companies' ? data as WatchPage : null;
  const savedPage = section === 'checks' && data && 'results' in data ? data as SavedPage : null;
  const saved = section === 'checks' && data && 'historical' in data ? data as Saved : null;
  return <section className="radar-content" aria-busy={busy}>
    <div className="radar-identity"><span>{me?.id === initialMe.id ? me.email : initialMe.email}</span><button type="button" disabled={busy} onClick={() => void run(signal => authRequest('auth/session', locale, 'DELETE', undefined, signal), () => { store.clear(); router.replace(accountPath(locale, 'login')); router.refresh(); })}>{t.logout}</button></div>
    {error && <div role="alert" className="notice" tabIndex={-1} ref={alert}><p>{error}</p><button type="button" onClick={() => { setError(''); startRefresh(() => router.refresh()); }}>{t.retry}</button></div>}
    {expired && <p role="status">{t.expired}</p>}
    {pending && section === 'checks' && <SaveConfirmation key={`${pending.requestId}:${locale}`} locale={locale} intent={pending} />}
    {watchPage && <><h2>{t.companies}</h2><p>{t.companyLimit}</p><p className="notice">{t.deliveryOff}</p>
      {!watchPage.results.length ? <p className="empty-state">{t.emptyCompanies}</p> : watchPage.results.map(watch => <WatchEditor key={watch.id} row={watch} locale={locale} onChange={value => setData({ ...watchPage, results: value ? watchPage.results.map(item => item.id === value.id ? value : item) : watchPage.results.filter(item => item.id !== watch.id) })} />)}
      {watchPage.next && <button type="button" disabled={busy} onClick={() => void run(signal => privateRequest<WatchPage>(`watches/?cursor=${encodeURIComponent(watchPage.next!)}`, locale, { signal }), value => setData({ ...value, results: [...watchPage.results, ...value.results] }))}>{checkMessages(locale).next}</button>}
      <Link href={`/${locale}/`}>{t.companies} →</Link>
    </>}
    {savedPage && <><h2>{t.checks}</h2>{!savedPage.results.length ? <p className="empty-state">{t.emptyChecks}</p> : savedPage.results.map(row => <article key={row.id} className="saved-card"><p className="status-tag">{t[row.status]}</p><h3><Link href={radarPath(locale, 'checks', row.id)}>{row.title}</Link></h3><time>{new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeStyle: 'short', timeZone: 'Europe/Berlin' }).format(new Date(row.updated_at))}</time></article>)}
      {savedPage.next && <button type="button" disabled={busy} onClick={() => void run(signal => privateRequest<SavedPage>(`saved-checks/?cursor=${encodeURIComponent(savedPage.next!)}`, locale, { signal }), value => setData({ ...value, results: [...savedPage.results, ...value.results] }))}>{checkMessages(locale).next}</button>}
    </>}
    {saved && <SavedRecord key={`${saved.id}:${saved.record_version}`} row={saved} locale={locale} />}
    {section === 'settings' && <Settings locale={locale} me={me ?? initialMe} onClosed={due => { generation.current++; controller.current?.abort(); setData(null); setClosed({ owner: initialMe.id, due }); store.clear(); }} />}
    {section === 'notifications' && <NotificationList locale={locale} initial={data as NoticePage} owner={initialMe.id} />}
  </section>;
}

function SaveConfirmation({ locale, intent }: { locale: Locale; intent: SaveIntent }) {
  const t = accountMessages(locale), { store, me } = useAccountSession(), router = useRouter();
  const [preview, setPreview] = useState<Historical | null>(null), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const generation = useRef(0), controller = useRef<AbortController | null>(null);
  useEffect(() => {
    const requests = generation;
    const abort = new AbortController(); controller.current = abort; const request = ++generation.current;
    const input = intent.input;
    const operation = input.flow === 'case' ? requestCheck(input.case_id!, locale, abort.signal, { definition_version: input.definition_version, answers: input.answers, mode: input.mode, csrf_token: csrf() }) : requestDiscovery<DiscoveryResponse>(locale, abort.signal, { definition_version: input.definition_version, answers: input.answers, csrf_token: csrf() });
    void operation.then(response => { if (generation.current === request && !abort.signal.aborted) setPreview(response); }).catch(caught => { if (!abort.signal.aborted) setError(accountError(caught instanceof AccountError ? caught : caught && typeof caught === 'object' && 'status' in caught ? new AccountError(Number(caught.status), 'code' in caught ? String(caught.code) : '') : caught, locale)); });
    return () => { requests.current++; abort.abort(); };
  }, [intent, locale, attempt]);
  async function save(update: boolean) {
    if (!me || !preview || busy) return;
    if (Date.now() >= intent.expires) { store.pending(null); setError(t.expired); return; }
    const actor = me.id, request = ++generation.current, abort = new AbortController(); controller.current?.abort(); controller.current = abort;
    setBusy(true); setError('');
    try {
      const row = await privateRequest<Saved>(`saved-checks/${update && intent.source ? intent.source.id + '/' : ''}`, locale, { method: update ? 'PATCH' : 'POST', body: intent.input, signal: abort.signal,
        headers: update ? { 'If-Match': `"${intent.source!.version}"` } : { 'Idempotency-Key': intent.requestId } });
      if (generation.current !== request || abort.signal.aborted || store.snapshot().me?.id !== actor) return;
      store.pending(null); store.source(null); router.push(radarPath(locale, 'checks', row.id)); router.refresh();
    } catch (caught) { if (generation.current === request && !abort.signal.aborted) setError(accountError(caught, locale)); }
    finally { if (generation.current === request) setBusy(false); }
  }
  return <section className="handoff-panel" data-testid="save-confirmation"><h2>{t.savingIntro}</h2>{error && <p className="notice" role="alert">{error}</p>}
    {!preview && error && <button type="button" onClick={() => { setError(''); setAttempt(value => value + 1); }}>{t.retry}</button>}
    {preview ? <><p>{preview.state === 'complete' ? t.completed : t.draft}</p><Answers response={preview} locale={locale} />
      <div className="wizard-controls"><button className="primary-link" type="button" disabled={busy} onClick={() => void save(false)}>{t.confirmSave}</button>
        {intent.source && (intent.source.status === 'draft' || preview.state === 'complete') && <button type="button" disabled={busy} onClick={() => void save(true)}>{t.updateSave}</button>}
      </div></> : !error && <p role="status">{checkMessages(locale).loading}</p>}
    <button type="button" onClick={() => { generation.current++; controller.current?.abort(); store.pending(null); }}>{t.cancel}</button>
  </section>;
}

function WatchEditor({ row, locale, onChange }: { row: Watch; locale: Locale; onChange: (row: Watch | null) => void }) {
  const t = accountMessages(locale), [events, setEvents] = useState(row.events), [reminders, setReminders] = useState(row.reminders), [busy, setBusy] = useState(false), [error, setError] = useState(''), [notice, setNotice] = useState('');
  const { store } = useAccountSession();
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), []);
  async function save(remove = false) {
    const actor = store.snapshot().me?.id; controller.current?.abort(); const abort = new AbortController(); controller.current = abort;
    setBusy(true); setError(''); setNotice('');
    try { const value = await privateRequest<Watch>(`watches/${row.company.id}/`, locale, { method: remove ? 'DELETE' : 'PUT', ...(remove ? {} : { body: { events, reminders } }), signal: abort.signal }); if (!abort.signal.aborted && actor === store.snapshot().me?.id) { onChange(remove ? null : value); setNotice(t.saved); } }
    catch (caught) { if (!abort.signal.aborted) setError(accountError(caught, locale)); } finally { if (!abort.signal.aborted) setBusy(false); }
  }
  return <article className="saved-card"><h3><Link href={row.company.paths[locale]}>{row.company.name}</Link></h3>
    {error && <p role="alert">{error}</p>}{notice && <p role="status">{notice}</p>}
    <form method="post" onSubmit={event => { event.preventDefault(); void save(); }}><fieldset disabled={busy}><label className="check-label"><input type="checkbox" checked={events} onChange={event => setEvents(event.target.checked)} />{t.events}</label><label className="check-label"><input type="checkbox" checked={reminders} onChange={event => setReminders(event.target.checked)} />{t.reminders}</label><div className="wizard-controls"><button type="submit">{t.saveSettings}</button><button type="button" onClick={() => void save(true)}>{t.remove}</button></div></fieldset></form>
  </article>;
}

function SavedRecord({ row, locale }: { row: Saved; locale: Locale }) {
  const t = accountMessages(locale), q = checkMessages(locale), c = catalogueMessages(locale), router = useRouter();
  const { store, me } = useAccountSession(), { store: checks } = useCheckSession(), { store: discovery } = useDiscoverySession();
  const [error, setError] = useState(''), [requestBusy, setBusy] = useState(false), [confirmDelete, setConfirmDelete] = useState(false), [transfer, setTransfer] = useState<Recheck | null>(null);
  const [refreshing, startRefresh] = useTransition(), busy = requestBusy || refreshing;
  const [transferMode, setTransferMode] = useState<'resume' | 'recheck'>('recheck');
  const controller = useRef<AbortController | null>(null), generation = useRef(0);
  useEffect(() => { const requests = generation; return () => { requests.current++; controller.current?.abort(); }; }, []);
  const [historical, setHistorical] = useState(row.historical as unknown as Historical);
  const available = row.current.available === true, changed = row.current.changed === true;
  const canCheck = available && (row.flow === 'discovery' || row.current.check_available !== false);
  const paths = row.current.paths as Record<Locale, string> | undefined;
  const result = 'result' in historical ? historical.result : null;
  function retry() {
    generation.current++; controller.current?.abort(); setBusy(false);
    setError(''); setConfirmDelete(false); setTransfer(null);
    startRefresh(() => router.refresh());
  }
  async function launch(answers: Record<string, unknown>, version: string, mode: 'check' | 'estimate', editing: boolean) {
    const abort = new AbortController(); controller.current?.abort(); controller.current = abort;
    const request = ++generation.current, actor = me?.id; setBusy(true); setError('');
    try {
      if (row.flow === 'case') {
        const response = await requestCheck(row.case_id!, locale, abort.signal, { definition_version: version, mode, answers, csrf_token: csrf() });
        if (generation.current !== request || abort.signal.aborted || store.snapshot().me?.id !== actor) return;
        checks.begin(); checks.set({ caseId: row.case_id!, version, answers: response.canonical_answers, response, mode: response.mode, locale, drafts: {}, editing: null });
      } else {
        const response = await requestDiscovery<DiscoveryResponse>(locale, abort.signal, { definition_version: version, answers, csrf_token: csrf() });
        if (generation.current !== request || abort.signal.aborted || store.snapshot().me?.id !== actor) return;
        const session: DiscoverySession = { version, answers: response.canonical_answers, response, locale, editing: null, drafts: {}, cursor: null, optionLists: {}, knownOptions: Object.fromEntries(response.questions.map(question => [question.id, Object.fromEntries([...question.options, ...question.selected_options].map(option => [option.value, option]))])) };
        discovery.set(session); discovery.handoff(null);
      }
      store.source(editing ? { id: row.id, version: row.record_version, definition_version: row.definition_version, status: row.status } : null);
      const path = paths?.[locale]; if (!path) throw new AccountError(404);
      router.push(path + (row.flow === 'case' ? locale === 'de' ? 'pruefen/' : 'check/' : ''));
    } catch (caught) { if (generation.current === request && !abort.signal.aborted) setError(accountError(caught instanceof AccountError ? caught : caught && typeof caught === 'object' && 'status' in caught ? new AccountError(Number(caught.status), 'code' in caught ? String(caught.code) : '') : caught, locale)); }
    finally { if (generation.current === request) setBusy(false); }
  }
  async function prepare(confirm = false, without = false) {
    const request = ++generation.current, actor = me?.id, abort = new AbortController(); controller.current?.abort(); controller.current = abort;
    setBusy(true); setError('');
    try {
      const proposal = await privateRequest<Recheck>(`saved-checks/${row.id}/recheck/`, locale, { method: 'POST', headers: { 'If-Match': `"${row.record_version}"` }, body: confirm ? { definition_version: transfer?.definition_version } : {}, signal: abort.signal });
      if (generation.current !== request || abort.signal.aborted || store.snapshot().me?.id !== actor) return;
      if (confirm) await launch(without ? {} : proposal.answers, proposal.definition_version, 'check', false); else { setTransferMode('recheck'); setTransfer(proposal); }
    } catch (caught) { if (generation.current === request && !abort.signal.aborted) setError(accountError(caught, locale)); } finally { if (generation.current === request) setBusy(false); }
  }
  async function remove() {
    const request = ++generation.current, actor = me?.id, abort = new AbortController(); controller.current?.abort(); controller.current = abort;
    setBusy(true); setError('');
    try { await privateRequest(`saved-checks/${row.id}/`, locale, { method: 'DELETE', signal: abort.signal, headers: { 'If-Match': `"${row.record_version}"` } }); if (generation.current !== request || abort.signal.aborted || store.snapshot().me?.id !== actor) return; store.source(null); router.push(radarPath(locale, 'checks')); router.refresh(); }
    catch (caught) { if (generation.current !== request || abort.signal.aborted || store.snapshot().me?.id !== actor) return; if (caught instanceof AccountError && caught.status === 404) { router.push(radarPath(locale, 'checks')); router.refresh(); } else setError(accountError(caught, locale)); } finally { if (generation.current === request) setBusy(false); }
  }
  async function more() {
    if (!('results' in historical) || !historical.next) return;
    const request = ++generation.current, actor = me?.id, abort = new AbortController(); controller.current?.abort(); controller.current = abort; setBusy(true); setError('');
    try { const value = await privateRequest<Saved>(`saved-checks/${row.id}/?cursor=${encodeURIComponent(historical.next)}`, locale, { signal: abort.signal }); if (generation.current !== request || abort.signal.aborted || store.snapshot().me?.id !== actor) return; const next = value.historical as unknown as DiscoveryResponse; setHistorical({ ...next, results: [...historical.results, ...next.results] }); }
    catch (caught) { if (generation.current === request && !abort.signal.aborted) setError(accountError(caught, locale)); } finally { if (generation.current === request) setBusy(false); }
  }
  return <article className="saved-record"><p className="eyebrow">{t.historic} · {new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeStyle: 'short', timeZone: 'Europe/Berlin' }).format(new Date(row.updated_at))}</p><h2>{row.title}</h2><p>{t.historicIntro}</p>
    {changed && <p className="notice">{t.changed}</p>}{!available && <p className="notice">{t.unavailable}</p>}{available && !canCheck && <p className="notice">{t.checkUnavailable}</p>}
    {available && row.flow === 'case' && <h3>{t.currentState}</h3>}
    {available && row.flow === 'case' && <dl className="case-status"><div><dt>{c.freshness}</dt><dd>{stateLabel(c.freshStates, String(row.current.freshness))}</dd></div><div><dt>{c.process}</dt><dd>{stateLabel(c.processStates, String(row.current.process_status))}</dd></div><div><dt>{c.action}</dt><dd>{Array.isArray(row.current.action_states) ? row.current.action_states.map(value => stateLabel(c.actionStates, String(value))).join(' · ') : '—'}</dd></div></dl>}
    {error && <div className="notice" role="alert"><p>{error}</p><button type="button" onClick={retry}>{t.retry}</button></div>}
    <p className="status-tag">{t[row.status]}</p><h3>{t.savedAnswers}</h3><Answers response={historical} locale={locale} />
    {result && <><h3>{q.outcomes[result.outcome]}</h3><p>{result.explanation}</p><ul>{result.reasons.map((reason, index) => <li key={index}>{q.truth[reason.state]} · {reason.text}</li>)}</ul>
      <h3>{q.estimateTitle}</h3>{result.estimate ? <><p>{new Intl.NumberFormat(locale, { style: 'currency', currency: 'EUR' }).format(result.estimate.amount_minor / 100)}</p><p>{result.estimate.label}</p><p>{q.period}: {result.estimate.period}</p><p>{q.assumptions}: {result.estimate.assumptions}</p><ul>{result.estimate.sources.map(source => <li key={source.url}><a href={source.url} rel="noreferrer">{source.publisher} ↗</a></li>)}</ul></> : <p>{q.noEstimate}</p>}{result.estimate_note && <p>{result.estimate_note}</p>}<p className="muted">{q.estimateDisclaimer}</p>
      <p>{result.limitations}</p><ul>{result.sources.map(source => <li key={source.url}><a href={source.url} rel="noreferrer">{source.publisher} ↗</a></li>)}</ul>
    </>}
    {'results' in historical && <div>{historical.results.map(candidate => <article className="saved-card" key={candidate.id}><h3>{candidate.title}</h3><CandidateCurrent locale={locale} value={(row.current.candidate_states as Record<string, unknown> | undefined)?.[candidate.id]} /><p>{candidate.companies.map(company => company.name).join(' · ')}</p><p>{[...candidate.products, ...candidate.legal_entities].map(item => item.name).join(' · ')}</p><ul>{candidate.reasons.map((reason, index) => <li key={index}>{q.truth[reason.state]} · {reason.text}<ul>{reason.sources.map(source => <li key={source.url}><a href={source.url} rel="noreferrer">{source.publisher} ↗</a></li>)}</ul></li>)}</ul>{(row.current.candidate_states as Record<string, { available?: boolean }> | undefined)?.[candidate.id]?.available && <Link href={candidate.paths[locale]}>{t.openPublic} →</Link>}</article>)}</div>}
    {'results' in historical && historical.next && <button type="button" disabled={busy} onClick={() => void more()}>{q.next}</button>}
    <div className="wizard-controls">{canCheck && !changed && <button type="button" disabled={busy} onClick={() => { if (checks.get() || discovery.get()) { setTransferMode('resume'); setTransfer({ definition_version: row.definition_version, record_version: row.record_version, flow: row.flow, case_id: row.case_id, answers: row.answers, proposals: [], paths: paths ?? {} }); } else void launch(row.answers, row.definition_version, row.mode, true); }}>{t.continue}</button>}
      {canCheck && <button type="button" disabled={busy} onClick={() => void prepare()}>{t.recheck}</button>}
      <button type="button" disabled={busy} onClick={() => setConfirmDelete(true)}>{t.delete}</button>{confirmDelete && <button type="button" disabled={busy} onClick={() => void remove()}>{t.confirmDelete}</button>}
    </div>
    {transfer && <section className="handoff-panel"><h3>{t.reviewTransfer}</h3>{(checks.get() || discovery.get()) && <p className="notice">{t.replaceWork}</p>}
      {transferMode === 'resume' ? <Answers response={historical} locale={locale} /> : transfer.proposals.length ? <dl className="transfer-values">{transfer.proposals.map((proposal, index) => <div key={index}><dt>{String(proposal.label)}</dt><dd>{String(proposal.display_value ?? proposal.value ?? t.unknown)}</dd></div>)}</dl> : <p>{t.noTransfer}</p>}
      <div className="wizard-controls"><button type="button" disabled={busy} onClick={() => transferMode === 'resume' ? void launch(row.answers, row.definition_version, row.mode, true) : void prepare(true)}>{t.confirmTransfer}</button>{transferMode === 'recheck' && <button type="button" disabled={busy} onClick={() => void prepare(true, true)}>{t.withoutTransfer}</button>}<button type="button" onClick={() => { generation.current++; controller.current?.abort(); setBusy(false); setTransfer(null); }}>{t.cancel}</button></div>
    </section>}
    {available && paths && <p><Link href={paths[locale]}>{t.openPublic} →</Link></p>}<Link href={radarPath(locale, 'checks')}>{t.back} ←</Link>
  </article>;
}

function Settings({ locale, me, onClosed }: { locale: Locale; me: Me; onClosed: (due: string) => void }) {
  const t = accountMessages(locale), { store } = useAccountSession(), router = useRouter();
  const [language, setLanguage] = useState(me.locale), [password, setPassword] = useState(''), [newPassword, setNewPassword] = useState(''), [email, setEmail] = useState('');
  const [notice, setNotice] = useState(''), [error, setError] = useState(''), [busy, setBusy] = useState(false);
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), []);
  async function auth(path: string, method: string, body?: unknown, apply?: (value: AuthReply) => void) {
    controller.current?.abort(); const abort = new AbortController(); controller.current = abort; setBusy(true); setError(''); setNotice('');
    try { const value = await authRequest(path, locale, method, body, abort.signal); if (abort.signal.aborted || store.snapshot().me?.id !== me.id) return; if (value.status === 401) { if (path === 'account/password/change') { store.clear(); router.replace(accountPath(locale, 'login')); router.refresh(); return; } throw new AccountError(400); } setNotice(t.saved); apply?.(value); }
    catch (caught) { if (!abort.signal.aborted) setError(accountError(caught, locale)); } finally { if (!abort.signal.aborted) setBusy(false); }
  }
  async function saveLanguage(event: FormEvent) {
    event.preventDefault(); controller.current?.abort(); const abort = new AbortController(); controller.current = abort; setBusy(true); setError('');
    try { await privateRequest('preferences/', locale, { method: 'PATCH', body: { locale: language }, signal: abort.signal }); if (abort.signal.aborted || store.snapshot().me?.id !== me.id) return; await store.reload(language); if (abort.signal.aborted || store.snapshot().me?.id !== me.id) return; router.push(radarPath(language, 'settings')); router.refresh(); }
    catch (caught) { if (!abort.signal.aborted) setError(accountError(caught, locale)); } finally { if (!abort.signal.aborted) setBusy(false); }
  }
  return <div className="account-form"><h2>{t.settings}</h2>{error && <p className="notice" role="alert">{error}</p>}{notice && <p role="status">{notice}</p>}
    <form method="post" onSubmit={event => void saveLanguage(event)}><fieldset disabled={busy}><label>{t.language}<select value={language} onChange={event => setLanguage(event.target.value as Locale)}><option value="de">Deutsch</option><option value="en">English</option></select></label><button type="submit">{t.saveSettings}</button></fieldset></form>
    <section><h3>{t.reauthenticate}</h3><form method="post" onSubmit={event => { event.preventDefault(); void auth('auth/reauthenticate', 'POST', { password }); }}><fieldset disabled={busy}><label>{t.currentPassword}<input type="password" autoComplete="current-password" value={password} onChange={event => setPassword(event.target.value)} required /></label><button type="submit">{t.reauthenticate}</button></fieldset></form></section>
    <section><h3>{t.changePassword}</h3><form method="post" onSubmit={event => { event.preventDefault(); void auth('account/password/change', 'POST', { current_password: password, new_password: newPassword }, () => { setNewPassword(''); setPassword(''); }); }}><fieldset disabled={busy}><label>{t.newPassword}<input type="password" autoComplete="new-password" minLength={12} value={newPassword} onChange={event => setNewPassword(event.target.value)} required /></label><button type="submit">{t.changePassword}</button></fieldset></form></section>
    <section><h3>{t.changeEmail}</h3><form method="post" onSubmit={event => { event.preventDefault(); void auth('account/email', 'POST', { email }, () => setNotice(t.sent)); }}><fieldset disabled={busy}><label>{t.email}<input type="email" autoComplete="email" value={email} onChange={event => setEmail(event.target.value)} required /></label><button type="submit">{t.changeEmail}</button></fieldset></form></section>
    <PrivacyControls locale={locale} me={me} onClosed={onClosed} />
  </div>;
}
