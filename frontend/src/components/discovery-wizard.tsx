"use client";
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useCallback, useEffect, useRef, useSyncExternalStore, type FormEvent } from 'react';
import { CheckError, type Answers } from '../lib/api/checks';
import { requestDiscovery, type Candidate, type DiscoveryQuestion, type DiscoveryResponse, type Handoff, type OptionsResponse } from '../lib/api/discovery';
import type { Locale } from '../lib/i18n';
import { catalogueMessages, stateLabel } from '../lib/i18n/catalogue';
import { checkMessages } from '../lib/i18n/checks';
import { discoveryMessages } from '../lib/i18n/discovery';
import { useCheckSession } from './check-session';
import { useDiscoverySession, type DiscoverySession } from './discovery-session';
import { ActionDetails } from './catalogue';
import { Share } from './share';
import { SaveCheck } from './save-check';
import { useAccountSession } from './account-session';
import { AccountError } from '../lib/api/accounts';
import { useMeasurement } from './measurement-provider';

type Props = { locale: Locale; shareUrl: string };
const selectors = ['services', 'companies'];
function rawValue(question: DiscoveryQuestion, session: DiscoverySession): unknown {
  if (Object.hasOwn(session.drafts, question.id)) return session.drafts[question.id];
  if (Object.hasOwn(session.answers, question.id)) return session.answers[question.id];
  return selectors.includes(question.answer_type) || question.answer_type === 'list' ? [] : '';
}
function through(session: DiscoverySession, id: string, raw: unknown): Answers {
  const ids = session.response.visited_question_ids;
  return { ...Object.fromEntries(ids.slice(0, ids.indexOf(id)).filter(key => Object.hasOwn(session.answers, key)).map(key => [key, session.answers[key]])), [id]: raw };
}
function known(questions: DiscoveryQuestion[]) {
  return Object.fromEntries(questions.map(question => [question.id, Object.fromEntries([...question.options, ...question.selected_options].map(option => [option.value, option]))]));
}
export function DiscoveryWizard(props: Props) {
  const interactive = useSyncExternalStore(() => () => {}, () => true, () => false);
  return interactive ? <DiscoveryContent {...props} /> : null;
}
function DiscoveryContent({ locale, shareUrl }: Props) {
  const { store: account } = useAccountSession();
  const { store: measurement } = useMeasurement();
  const { store, session, handoff, pending: busy, error, notice } = useDiscoverySession();
  const { store: checks } = useCheckSession();
  const router = useRouter(), t = discoveryMessages(locale), q = checkMessages(locale);
  const controller = useRef<AbortController | null>(null), heading = useRef<HTMLHeadingElement>(null), alert = useRef<HTMLDivElement>(null);
  const execute = useCallback(async (send?: { answers: Answers; cursor?: string | null }) => {
    const operation = store.operation();
    measurement.open(operation, 'case-discovery', locale);
    if (send) measurement.phase(operation, 'action_start', locale);
    controller.current?.abort();
    const abort = new AbortController(); controller.current = abort;
    const generation = store.begin(), timeout = setTimeout(() => abort.abort(), 8000);
    try {
      const previous = store.get();
      let data: DiscoveryResponse, cursor = send?.cursor ?? null;
      if (send && previous) data = await requestDiscovery(locale, abort.signal, { definition_version: previous.version, answers: send.answers, cursor, csrf_token: previous.response.csrf_token });
      else {
        data = await requestDiscovery<DiscoveryResponse>(locale, abort.signal);
        if (previous && previous.version !== data.definition_version) throw new CheckError(409, 'RULESET_CHANGED');
        if (previous) {
          cursor = previous.locale === locale ? previous.cursor : null;
          data = await requestDiscovery(locale, abort.signal, { definition_version: previous.version, answers: previous.answers, cursor, csrf_token: data.csrf_token });
        }
      }
      const keep = !send ? store.get() : null;
      const editing = keep?.editing && data.visited_question_ids.includes(keep.editing) ? keep.editing : null;
      const next: DiscoverySession = { version: data.definition_version, answers: data.canonical_answers, response: data, locale, editing, drafts: keep?.drafts ?? {}, cursor, optionLists: {}, knownOptions: known(data.questions) };
      const question = data.questions.find(item => item.id === editing) ?? data.question;
      if (question && selectors.includes(question.answer_type) && (keep && Object.hasOwn(keep.drafts, question.id) || next.drafts[`query:${question?.id}`])) {
        const query = String(next.drafts[`query:${question.id}`] ?? '');
        const options = await requestDiscovery<OptionsResponse>(locale, abort.signal, { definition_version: next.version, answers: through(next, question.id, rawValue(question, next)), question_id: question.id, q: query, csrf_token: data.csrf_token }, 'options/');
        next.optionLists[question.id] = { rows: options.results, next: options.next, q: query };
        next.knownOptions[question.id] = Object.fromEntries([...question.options, ...options.results, ...options.selected_options].map(option => [option.value, option]));
      }
      const pendingHandoff = store.getHandoff();
      const translatedHandoff = pendingHandoff && !pendingHandoff.confirmed && pendingHandoff.locale !== locale
        ? await requestDiscovery<Handoff>(locale, abort.signal, { definition_version: next.version, answers: next.answers, case_id: pendingHandoff.case_id, case_definition_version: pendingHandoff.case_definition_version, csrf_token: data.csrf_token }, 'handoff/')
        : null;
      if (store.generation() !== generation || abort.signal.aborted) return;
      store.set(next);
      if (translatedHandoff && pendingHandoff) store.handoff({ ...translatedHandoff, answers: next.answers, confirmed: false, locale });
    } catch (caught) {
      if (store.generation() === generation) { measurement.phase(operation, 'action_error', locale); store.error(caught instanceof CheckError ? caught : new CheckError(503, 'SERVICE_UNAVAILABLE')); }
    } finally { clearTimeout(timeout); store.finish(generation); }
  }, [locale, store, measurement]);
  useEffect(() => { void execute(); return () => controller.current?.abort(); }, [execute]);
  const active = session?.locale === locale ? session : null;
  const question = active?.response.questions.find(item => item.id === active.editing) ?? active?.response.question;
  const pending = handoff && !handoff.confirmed ? handoff : null;
  useEffect(() => { if (active?.response.configured && !question && !pending && !busy && !error) measurement.phase(store.operation(), 'result_success', locale); }, [active, question, pending, busy, error, measurement, store, locale]);
  const focusKey = `${locale}:${pending ? 'handoff' : active ? question?.id ?? 'results' : 'loading'}`;
  useEffect(() => { if (!focusKey.endsWith('loading')) heading.current?.focus(); }, [focusKey]);
  useEffect(() => { if (error) alert.current?.focus(); }, [error]);
  function draft(key: string, value: unknown) {
    if (!key.startsWith('query:')) measurement.phase(store.operation(), 'action_start', locale);
    const current = store.get();
    if (current) store.set({ ...current, drafts: { ...current.drafts, [key]: value } });
    store.error(null);
  }
  function submit(event?: FormEvent, unknown = false) {
    event?.preventDefault();
    if (!active || !question || busy) return;
    measurement.phase(store.operation(), 'action_start', locale);
    let value = unknown ? null : rawValue(question, active);
    if (!unknown && question.answer_type === 'integer') {
      if (!/^-?[0-9]+$/.test(String(value))) { measurement.phase(store.operation(), 'action_error', locale); store.error(new CheckError(400, 'INVALID_ANSWER')); return; }
      value = Number(value);
    }
    if (!unknown && question.answer_type === 'decimal' && typeof value === 'string') value = value.trim().replace(',', '.');
    const changedSelector = selectors.includes(question.answer_type) && JSON.stringify(value) !== JSON.stringify(active.answers[question.id]);
    void execute({ answers: changedSelector ? through(active, question.id, value) : { ...active.answers, [question.id]: value } });
  }
  async function options(query: string, cursor: string | null = null) {
    if (!active || !question || busy) return;
    controller.current?.abort(); const abort = new AbortController(); controller.current = abort;
    const generation = store.begin(), timeout = setTimeout(() => abort.abort(), 8000);
    try {
      const data = await requestDiscovery<OptionsResponse>(locale, abort.signal, { definition_version: active.version, answers: through(active, question.id, rawValue(question, active)), question_id: question.id, q: query, cursor, csrf_token: active.response.csrf_token }, 'options/');
      if (store.generation() !== generation || abort.signal.aborted) return;
      const current = store.get(); if (!current) return;
      const rows = cursor ? [...(current.optionLists[question.id]?.rows ?? question.options), ...data.results] : data.results;
      store.set({ ...current, optionLists: { ...current.optionLists, [question.id]: { rows, next: data.next, q: query } }, knownOptions: { ...current.knownOptions, [question.id]: { ...current.knownOptions[question.id], ...Object.fromEntries([...data.results, ...data.selected_options].map(option => [option.value, option])) } } });
    } catch (caught) { if (store.generation() === generation) { measurement.phase(store.operation(), 'action_error', locale); store.error(caught instanceof CheckError ? caught : new CheckError(503, 'SERVICE_UNAVAILABLE')); } }
    finally { clearTimeout(timeout); store.finish(generation); }
  }
  async function prepare(candidate: Candidate, confirm = false) {
    if (!active || busy) return;
    controller.current?.abort(); const abort = new AbortController(); controller.current = abort;
    const generation = store.begin(), timeout = setTimeout(() => abort.abort(), 8000);
    try {
      const data = await requestDiscovery<Handoff>(locale, abort.signal, { definition_version: active.version, answers: active.answers, case_id: candidate.id, case_definition_version: candidate.case_definition_version, csrf_token: active.response.csrf_token }, 'handoff/');
      if (store.generation() !== generation || abort.signal.aborted) return;
      store.handoff({ ...data, answers: active.answers, confirmed: confirm, locale });
      if (confirm) { checks.begin(); checks.set(null); router.push(data.paths[locale] + (locale === 'de' ? 'pruefen/' : 'check/')); }
    } catch (caught) { if (store.generation() === generation) { measurement.phase(store.operation(), 'action_error', locale); store.error(caught instanceof CheckError ? caught : new CheckError(503, 'SERVICE_UNAVAILABLE')); } }
    finally { clearTimeout(timeout); store.finish(generation); }
  }
  function startFresh() {
    if (!pending) return;
    store.handoff(null); checks.begin(); checks.set(null);
    router.push(pending.paths[locale] + (locale === 'de' ? 'pruefen/' : 'check/'));
  }
  function restart() { measurement.cancel(store.operation(), locale); account.source(null); controller.current?.abort(); store.clear(); void execute(); }
  function cancelRequest() { measurement.phase(store.operation(), 'action_cancel', locale); const generation = store.begin(); controller.current?.abort(); store.finish(generation); store.notice(q.cancelled); }
  const locked = error?.status === 409;
  const message = error?.status === 409 ? q.versionChanged : error?.status === 403 ? q.security : error?.status === 429 ? q.rate : error?.status === 400 ? q.invalid : error?.status === 404 ? q.notFound : q.unavailable;
  const selected = active && question ? rawValue(question, active) : '';
  const listed = question ? active?.optionLists[question.id] : null;
  const rows = listed?.rows ?? question?.options ?? [];
  const query = question ? String(active?.drafts[`query:${question.id}`] ?? '') : '';
  const existing = pending && checks.get()?.caseId === pending.case_id && Object.keys(checks.get()?.answers ?? {}).length > 0;
  const target = pending ? active?.response.results.find(item => item.id === pending.case_id) : null;
  const checkPath = pending ? pending.paths[locale] + (locale === 'de' ? 'pruefen/' : 'check/') : '';
  return <section className="wizard discovery-wizard" aria-busy={busy}>
    {busy && <p role="status">{active ? q.sending : q.loading}</p>}
    {notice && <p role="status">{notice}</p>}
    {error && <div className="notice" role="alert" tabIndex={-1} ref={alert}><p>{message}</p>
      {locked ? <button type="button" onClick={restart}>{q.restart}</button> : error.status !== 400 && <button type="button" disabled={busy} onClick={() => void execute()}>{q.retry}</button>}
    </div>}
    {!locked && active && (pending ? <section className="handoff-panel" data-testid="handoff-panel">
      <h2 tabIndex={-1} ref={heading}>{t.handoffTitle}</h2><h3>{pending.title}</h3><p>{t.handoffIntro}</p>
      {pending.proposals.length ? <dl className="transfer-values">{pending.proposals.map(item => <div key={item.question_id}><dt>{item.label}</dt><dd>{item.display_value}<small>{t.from}: {item.source_label}</small></dd></div>)}</dl> : <p>{t.noProposals}</p>}
      {existing && <p className="notice">{t.existing}</p>}
      <div className="wizard-controls">
        {existing && <Link href={checkPath} onClick={() => store.handoff(null)}>{t.continueExisting}</Link>}
        {pending.proposals.length > 0 && target && <button className="primary-link" type="button" disabled={busy} onClick={() => void prepare(target, true)}>{existing ? t.replace : t.confirm}</button>}
        <button type="button" disabled={busy} onClick={startFresh}>{t.startFresh}</button>
        <button type="button" disabled={busy} onClick={() => store.handoff(null)}>{t.backResults}</button>
      </div>
    </section> : question ? <>
      {active.editing && <label className="edit-question">{q.editQuestion}<select disabled={busy} value={question.id} onChange={event => store.set({ ...active, editing: event.target.value })}>{active.response.questions.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}</select></label>}
      <h2 tabIndex={-1} ref={heading} data-testid="discovery-question">{question.label}</h2><p id={`discovery-help-${question.id}`}>{question.help}</p>
      {selectors.includes(question.answer_type) && <>
        <form className="search-form" onSubmit={event => { event.preventDefault(); void options(query); }}><label htmlFor="discovery-option-search">{question.id === 'services' ? t.serviceSearch : t.search}</label><div className="search-controls"><input id="discovery-option-search" type="search" maxLength={200} value={query} disabled={busy} onChange={event => draft(`query:${question.id}`, event.target.value)} /><button type="submit" disabled={busy}>{t.searchButton}</button></div></form>
        {Array.isArray(selected) && selected.length > 0 && <div className="selected-options"><p>{t.selected}: {selected.length}</p>{selected.map(value => <button key={String(value)} type="button" disabled={busy} onClick={() => draft(question.id, selected.filter(item => item !== value))}>{active.knownOptions[question.id]?.[String(value)]?.label ?? String(value)} ×</button>)}</div>}
      </>}
      <form onSubmit={submit}><fieldset disabled={busy} aria-describedby={`discovery-help-${question.id}`}><legend className="visually-hidden">{question.label}</legend>
        {question.minimum !== null && <p className="muted">{q.bounds}: {question.minimum} – {question.maximum}</p>}
        {['services', 'companies', 'bool', 'enum', 'list'].includes(question.answer_type) ? <div className="answer-options">
          {(question.answer_type === 'bool' ? [{ value: 'true', label: q.yes }, { value: 'false', label: q.no }] : rows).map(option => {
            const value = question.answer_type === 'bool' ? option.value === 'true' : option.value;
            const multiple = ['services', 'companies', 'list'].includes(question.answer_type);
            const checked = multiple ? Array.isArray(selected) && selected.includes(value) : selected === value;
            return <label key={option.value}><input type={multiple ? 'checkbox' : 'radio'} name={question.id} checked={checked} onChange={() => {
              if (multiple) { const values = Array.isArray(selected) ? selected : []; draft(question.id, checked ? values.filter(item => item !== value) : [...values, value]); }
              else draft(question.id, value);
            }} /><span>{option.label}{'detail' in option && option.detail && <small>{option.detail}</small>}</span></label>;
          })}
          {selectors.includes(question.answer_type) && rows.length === 0 && <p>{t.noOptions}</p>}
        </div> : <label className="number-answer"><span className="visually-hidden">{question.label}</span><input type={question.answer_type === 'date' ? 'date' : question.answer_type === 'integer' ? 'number' : 'text'} inputMode={question.answer_type === 'decimal' ? 'decimal' : undefined}
          value={typeof selected === 'string' || typeof selected === 'number' ? selected : ''} maxLength={64} min={question.answer_type !== 'decimal' ? question.minimum ?? undefined : undefined} max={question.answer_type !== 'decimal' ? question.maximum ?? undefined : undefined} step={question.answer_type === 'integer' ? 1 : undefined} onChange={event => draft(question.id, event.target.value)} aria-invalid={error?.status === 400 || undefined} /></label>}
        <div className="wizard-controls"><button className="primary-link" type="submit">{q.next} →</button><button type="button" onClick={() => submit(undefined, true)}>{q.unknown}</button>
          {active.response.visited_question_ids.indexOf(question.id) > 0 && <button type="button" onClick={() => store.set({ ...active, editing: active.response.visited_question_ids[active.response.visited_question_ids.indexOf(question.id) - 1] })}>{q.back}</button>}
        </div></fieldset></form>
      {selectors.includes(question.answer_type) && (listed ? listed.next : question.options_next) && <button type="button" disabled={busy} onClick={() => void options(listed?.q ?? '', listed ? listed.next : question.options_next)}>{t.moreOptions}</button>}
    </> : <section data-testid="discovery-results"><h2 tabIndex={-1} ref={heading}>{t.results}</h2><p>{active.response.catalogue_notice}</p>
      {!active.response.configured && <p>{t.unconfigured}</p>}
      {active.response.results.length === 0 ? <p className="empty-state">{t.empty}</p> : active.response.results.map(candidate => <CandidateCard key={candidate.id} candidate={candidate} locale={locale} busy={busy} prepare={() => void prepare(candidate)} />)}
      <div className="wizard-controls">{active.response.next && <button type="button" disabled={busy} onClick={() => void execute({ answers: active.answers, cursor: active.response.next })}>{t.moreCases}</button>}{active.cursor && <button type="button" disabled={busy} onClick={() => void execute({ answers: active.answers })}>{t.firstPage}</button>}
        {active.response.visited_question_ids.length > 0 && <button type="button" disabled={busy} onClick={() => store.set({ ...active, editing: active.response.visited_question_ids[0] })}>{q.change}</button>}
      </div><Share locale={locale} url={shareUrl} title={t.share} />
    </section>)}
    {busy && <button type="button" onClick={cancelRequest}>{q.abort}</button>}
    {!locked && active && !pending && <SaveCheck locale={locale} disabled={busy} completed={!question && active.response.state === 'complete'} input={() => {
      let answers = { ...active.answers };
      if (question && Object.hasOwn(active.drafts, question.id)) {
        let value = active.drafts[question.id];
        if (question.answer_type === 'integer') { if (!/^-?[0-9]+$/.test(String(value))) throw new AccountError(400); value = Number(value); }
        if (question.answer_type === 'decimal' && typeof value === 'string') value = value.trim().replace(',', '.');
        answers = selectors.includes(question.answer_type) ? through(active, question.id, value) : { ...answers, [question.id]: value };
      }
      return { flow: 'discovery', definition_version: active.version, mode: 'check', answers };
    }} />}
    <p className="muted">{t.privacy}</p><div className="wizard-controls"><Link href={`/${locale}/`} onClick={() => { measurement.cancel(store.operation(), locale); account.source(null); controller.current?.abort(); store.clear(); }}>{t.cancel}</Link><Link href={`/${locale}/`}>{t.catalogue} ↗</Link></div>
  </section>;
}

function CandidateCard({ candidate, locale, busy, prepare }: { candidate: Candidate; locale: Locale; busy: boolean; prepare: () => void }) {
  const t = discoveryMessages(locale), c = catalogueMessages(locale), q = checkMessages(locale);
  return <article className="candidate-card" data-testid="discovery-candidate"><p className="eyebrow">{candidate.companies.map(company => company.name).join(' · ')}</p><h3><Link href={candidate.paths[locale]}>{candidate.title}</Link></h3><p>{candidate.summary}</p>
    <p className="status-tag">{candidate.selection_state === 'criteria_match' ? t.matched : t.uncertain}</p>
    <dl className="case-status"><div><dt>{q.freshness}</dt><dd>{stateLabel(c.freshStates, candidate.source_freshness)}</dd></div><div><dt>{q.process}</dt><dd>{stateLabel(c.processStates, candidate.process_status)}</dd></div><div><dt>{q.reviewed}</dt><dd>{candidate.reviewed_at ? new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeZone: 'Europe/Berlin' }).format(new Date(candidate.reviewed_at)) : '—'}</dd></div></dl>
    <h4>{t.context}</h4><p>{[...candidate.products, ...candidate.legal_entities].map(item => item.name).join(' · ') || t.noContext}</p>
    <h4>{t.why}</h4><ul className="reason-list">{candidate.reasons.map((reason, index) => <li key={index}><strong>{q.truth[reason.state]}</strong> · {reason.text}<ul>{reason.sources.map(source => <li key={source.url}><a href={source.url} rel="noreferrer">{source.publisher} ↗</a></li>)}</ul></li>)}</ul>
    {candidate.reasons.some(reason => reason.state === 'unknown') && <p className="caution">{t.unknown}</p>}
    {candidate.actions.map((action, index) => <ActionDetails key={index} action={action} locale={locale} />)}
    <div className="wizard-controls"><Link href={candidate.paths[locale]}>{t.openCase} →</Link>{candidate.check_available ? <button type="button" className="primary-link" disabled={busy} onClick={prepare}>{t.startCheck}</button> : <p>{t.informationOnly}</p>}</div>
  </article>;
}
