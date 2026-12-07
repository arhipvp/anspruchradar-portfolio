"use client";
import { useCallback, useEffect, useRef, useSyncExternalStore, type FormEvent } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useCheckSession, type Session } from './check-session';
import { useDiscoverySession } from './discovery-session';
import { SaveCheck } from './save-check';
import { useAccountSession } from './account-session';
import { AccountError } from '../lib/api/accounts';
import { useMeasurement } from './measurement-provider';
import { Share } from './share';
import { ActionDetails } from './catalogue';
import { CheckError, requestCheck, type Answers, type CheckResponse, type Mode, type Question } from '../lib/api/checks';
import type { Locale } from '../lib/i18n';
import { checkMessages } from '../lib/i18n/checks';
import { catalogueMessages, stateLabel } from '../lib/i18n/catalogue';
import { discoveryMessages, discoveryPaths } from '../lib/i18n/discovery';

type Props = {
  caseId: string; locale: Locale; casePath: string; checkPath: string; shareUrl: string;
};
export function CheckWizard(props: Props) {
  const interactive = useSyncExternalStore(() => () => {}, () => true, () => false);
  return interactive ? <CheckWizardContent {...props} /> : null;
}
function CheckWizardContent({ caseId, locale, casePath, shareUrl }: Props) {
  const { store: account } = useAccountSession();
  const { store: measurement } = useMeasurement();
  const { store, session, pending: busy, error, notice } = useCheckSession();
  const { store: discovery, session: discoverySession } = useDiscoverySession();
  const router = useRouter(), d = discoveryMessages(locale);
  const t = checkMessages(locale), c = catalogueMessages(locale);
  const controller = useRef<AbortController | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const errorHeading = useRef<HTMLDivElement>(null);

  const execute = useCallback(async (send?: { mode: Mode; answers: Answers }) => {
    const operation = store.operation(caseId);
    measurement.open(operation, 'case-check', locale);
    if (send) measurement.phase(operation, 'action_start', locale);
    controller.current?.abort();
    const abort = new AbortController();
    controller.current = abort;
    const generation = store.begin();
    const timeout = setTimeout(() => abort.abort(), 8000);
    try {
      const saved = store.get();
      const previous = saved?.caseId === caseId ? saved : null;
      const handoff = discovery.getHandoff();
      const transfer = handoff?.confirmed && handoff.case_id === caseId ? handoff : null;
      let data: CheckResponse;
      if (send && previous) {
        data = await requestCheck(caseId, locale, abort.signal, {
          definition_version: previous.version, csrf_token: previous.response.csrf_token, ...send,
        });
      } else {
        data = await requestCheck(caseId, locale, abort.signal);
        if (transfer) {
          measurement.phase(operation, 'action_start', locale);
          if (data.definition_version !== transfer.case_definition_version) throw new CheckError(409, 'RULESET_CHANGED');
          data = await requestCheck(caseId, locale, abort.signal, { definition_version: data.definition_version, mode: 'check', answers: Object.fromEntries(transfer.proposals.map(item => [item.question_id, item.value])), csrf_token: data.csrf_token });
        }
        if (previous && data.definition_version !== previous.version) throw new CheckError(409, 'RULESET_CHANGED');
        if (previous && !transfer) data = await requestCheck(caseId, locale, abort.signal, {
          definition_version: previous.version, mode: previous.mode, answers: previous.answers, csrf_token: data.csrf_token,
        });
      }
      if (store.generation() !== generation || abort.signal.aborted) return;
      const current = store.get();
      const keep = !send && current?.caseId === caseId ? current : null;
      store.set({ caseId, version: data.definition_version, answers: data.canonical_answers,
        response: data, mode: data.mode, locale, drafts: keep?.drafts ?? {},
        editing: keep?.editing && data.visited_question_ids.includes(keep.editing) ? keep.editing : null });
      if (transfer) { discovery.consume(transfer); store.notice(discoveryMessages(locale).transferred); }
    } catch (caught) {
      if (store.generation() !== generation) return;
      measurement.phase(operation, 'action_error', locale);
      store.error(caught instanceof CheckError ? caught : new CheckError(503, 'SERVICE_UNAVAILABLE'));
    } finally {
      clearTimeout(timeout);
      store.finish(generation);
    }
  }, [caseId, locale, store, discovery, measurement]);

  useEffect(() => {
    void execute();
    return () => { controller.current?.abort(); };
  }, [execute]);
  const active = session?.caseId === caseId && session.locale === locale ? session : null;
  const response = active?.response;
  const question = response?.questions.find(q => q.id === active?.editing) ?? response?.question;
  const focusKey = active ? `${question?.id ?? 'result'}:${active.locale}` : 'loading';
  useEffect(() => { if (focusKey !== 'loading') heading.current?.focus(); }, [focusKey]);
  useEffect(() => { if (error) errorHeading.current?.focus(); }, [error]);

  function draftValue(q: Question, current: Session) {
    if (Object.hasOwn(current.drafts, q.id)) return current.drafts[q.id];
    const answer = current.answers[q.id];
    return answer === undefined ? (q.answer_type === 'list' ? [] : '') : answer;
  }
  function update(q: Question, value: unknown) {
    measurement.phase(store.operation(caseId), 'action_start', locale);
    const current = store.get();
    if (current?.caseId === caseId) store.set({ ...current, drafts: { ...current.drafts, [q.id]: value } });
    store.error(null);
  }
  function submit(event?: FormEvent, unknown = false) {
    event?.preventDefault();
    if (!active || !question || busy) return;
    measurement.phase(store.operation(caseId), 'action_start', locale);
    let value = unknown ? null : draftValue(question, active);
    if (!unknown && question.answer_type === 'integer') {
      if (typeof value !== 'string' && typeof value !== 'number' || String(value).trim() === '' || !/^-?[0-9]+$/.test(String(value))) {
        measurement.phase(store.operation(caseId), 'action_error', locale); store.error(new CheckError(400, 'INVALID_ANSWER')); return;
      }
      value = Number(value);
    }
    if (!unknown && question.answer_type === 'decimal' && typeof value === 'string') value = value.trim().replace(',', '.');
    void execute({ mode: active.mode, answers: { ...active.answers, [question.id]: value } });
  }
  function back() {
    if (!active || !question) return;
    const index = active.response.visited_question_ids.indexOf(question.id);
    if (index > 0) store.set({ ...active, editing: active.response.visited_question_ids[index - 1] });
  }
  function cancelRequest() {
    measurement.phase(store.operation(caseId), 'action_cancel', locale);
    const generation = store.begin(); controller.current?.abort(); store.finish(generation); store.notice(t.cancelled);
  }
  function restart() { measurement.cancel(store.operation(caseId), locale); account.source(null); store.begin(); store.set(null); discovery.handoff(null); router.refresh(); void execute(); }
  const raw = active && question ? draftValue(question, active) : '';
  const result = !question ? response?.result : null;
  useEffect(() => { if (result && !busy && !error) measurement.phase(store.operation(caseId), 'result_success', locale); }, [result, busy, error, measurement, store, caseId, locale]);
  const errorText = error?.status === 409 ? t.versionChanged : error?.status === 403 ? t.security : error?.status === 429 ? t.rate : error?.status === 400 ? t.invalid : error?.status === 404 ? t.notFound : t.unavailable;
  const locked = error?.status === 409 || error?.status === 404;

  return <section className="wizard" aria-busy={busy}>
    {busy && <p role="status">{active ? t.sending : t.loading}</p>}
    {notice && <p role="status">{notice}</p>}
    {!active && !busy && !error && <button type="button" onClick={() => void execute()}>{t.retry}</button>}
    {error && <div className="notice" role="alert" tabIndex={-1} ref={errorHeading}>
      <p>{errorText}</p>
      {error.status === 409 ? <button type="button" onClick={restart}>{t.restart}</button> :
        error.status !== 400 && error.status !== 404 && <button type="button" disabled={busy} onClick={() => void execute()}>{t.retry}</button>}
    </div>}
    {!locked && active && <>
      <p className="muted">{t.revision}: {active.response.revision_number}{active.mode === 'estimate' && <> · {t.estimatePhase}</>}</p>
      {question ? <form onSubmit={submit}>
        {active.editing && <label className="edit-question">{t.editQuestion}
          <select value={question.id} disabled={busy} onChange={event => store.set({ ...active, editing: event.target.value })}>
            {active.response.questions.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
          </select>
        </label>}
        <h2 ref={heading} tabIndex={-1} data-testid="question-heading">{question.label}</h2>
        <fieldset disabled={busy} aria-describedby={`help-${question.id}`}>
          <legend className="visually-hidden">{question.label}</legend>
          <p id={`help-${question.id}`}>{question.help}</p>
          {question.minimum !== null && <p className="muted">{t.bounds}: {question.minimum} – {question.maximum}</p>}
          {question.answer_type === 'decimal' && <p className="muted">{t.decimalHint}</p>}
          {['bool', 'enum', 'list'].includes(question.answer_type) ? <div className="answer-options">
            {(question.answer_type === 'bool' ? [{ value: 'true', label: t.yes }, { value: 'false', label: t.no }] : question.options).map(option => {
              const value = question.answer_type === 'bool' ? option.value === 'true' : option.value;
              const selected = question.answer_type === 'list' ? Array.isArray(raw) && raw.includes(value) : raw === value;
              return <label key={option.value}><input type={question.answer_type === 'list' ? 'checkbox' : 'radio'} name={question.id}
                value={option.value} checked={selected} onChange={() => update(question, question.answer_type === 'list' ?
                  (selected ? (raw as string[]).filter(item => item !== value) : [...(Array.isArray(raw) ? raw : []), value]) : value)} />{option.label}</label>;
            })}
          </div> : <label className="number-answer"><span className="visually-hidden">{question.label}</span>
            <input type={question.answer_type === 'date' ? 'date' : question.answer_type === 'integer' ? 'number' : 'text'}
              inputMode={question.answer_type === 'decimal' ? 'decimal' : undefined} value={typeof raw === 'string' || typeof raw === 'number' ? raw : ''}
              min={question.answer_type !== 'decimal' ? question.minimum ?? undefined : undefined}
              max={question.answer_type !== 'decimal' ? question.maximum ?? undefined : undefined}
              step={question.answer_type === 'integer' ? 1 : undefined} maxLength={64}
              onChange={event => update(question, event.target.value)} aria-invalid={error?.status === 400 || undefined} />
          </label>}
          <div className="wizard-controls">
            <button className="primary-link" type="submit">{t.next} →</button>
            <button type="button" onClick={() => submit(undefined, true)}>{t.unknown}</button>
            {active.response.visited_question_ids.indexOf(question.id) > 0 && <button type="button" onClick={back}>{t.back}</button>}
          </div>
        </fieldset>
        {active.mode === 'estimate' && <button type="button" disabled={busy} onClick={() => void execute({ mode: 'check', answers: active.answers })}>{t.skip}</button>}
      </form> : result && <div className="check-result" data-testid="check-result">
        <p className="eyebrow">{t.result}</p><h2 ref={heading} tabIndex={-1}>{t.outcomes[result.outcome]}</h2>
        <p>{result.explanation}</p>
        {result.source_freshness !== 'fresh' && <p className="notice">{t.stale}</p>}
        <dl className="case-status">
          <div><dt>{t.freshness}</dt><dd>{stateLabel(c.freshStates, result.source_freshness)}</dd></div>
          <div><dt>{t.process}</dt><dd>{stateLabel(c.processStates, result.process_status)}</dd></div>
          <div><dt>{t.reviewed}</dt><dd>{result.reviewed_at ? new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeZone: 'Europe/Berlin' }).format(new Date(result.reviewed_at)) : '—'}</dd></div>
        </dl>
        <h3>{t.why}</h3><ul className="reason-list">{result.reasons.map((reason, index) => <li key={index}>
          <strong>{t.truth[reason.state]}</strong> · {reason.text}
          <ul>{reason.sources.map(source => <li key={source.url}><a href={source.url} rel="noreferrer">{source.publisher} ↗</a></li>)}</ul>
        </li>)}</ul>
        <section className="detail-section"><h3>{t.estimateTitle}</h3>
          {result.estimate ? <>
            <p className="estimate-amount" data-testid="estimate-amount">{new Intl.NumberFormat(locale, { style: 'currency', currency: 'EUR' }).format(result.estimate.amount_minor / 100)}</p>
            <p>{result.estimate.label}</p><p>{t.period}: {result.estimate.period}</p><p>{t.assumptions}: {result.estimate.assumptions}</p>
            <ul>{result.estimate.sources.map(source => <li key={source.url}><a href={source.url} rel="noreferrer">{source.publisher} ↗</a></li>)}</ul>
          </> : <p>{t.noEstimate}</p>}
          {result.estimate_note && <p>{result.estimate_note}</p>}
          <p className="muted">{t.estimateDisclaimer}</p>
          {result.estimate_available && active.mode === 'check' && <button className="primary-link" type="button" disabled={busy} onClick={() => void execute({ mode: 'estimate', answers: active.answers })}>{t.estimateStart}</button>}
        </section>
        <section className="detail-section"><h3>{t.limits}</h3><p className="prose">{result.limitations}</p></section>
        <section className="detail-section"><h3>{t.nextStep}</h3><p className="prose">{result.next_step}</p><h3>{t.action}</h3>
          {result.actions.map((action, index) => <ActionDetails action={action} locale={locale} key={index} />)}
        </section>
        <section className="detail-section"><h3>{t.sources}</h3><ul>{result.sources.map(source => <li key={source.url}><a href={source.url} rel="noreferrer">{source.publisher} ↗</a></li>)}</ul></section>
        <div className="wizard-controls"><button type="button" disabled={busy} onClick={() => store.set({ ...active, editing: active.response.visited_question_ids[0] })}>{t.change}</button></div>
        <Share locale={locale} title={t.information} url={shareUrl} />
      </div>}
    </>}
    {busy && <button type="button" onClick={cancelRequest}>{t.abort}</button>}
    <p className="muted">{t.privacy}</p>
    {!locked && active && <SaveCheck locale={locale} disabled={busy} completed={!question && active.response.state === 'complete'} input={() => {
      const answers = { ...active.answers };
      if (question && Object.hasOwn(active.drafts, question.id)) {
        let value = active.drafts[question.id];
        if (question.answer_type === 'integer') { if (!/^-?[0-9]+$/.test(String(value))) throw new AccountError(400); value = Number(value); }
        if (question.answer_type === 'decimal' && typeof value === 'string') value = value.trim().replace(',', '.');
        answers[question.id] = value;
      }
      return { flow: 'case', case_id: caseId, definition_version: active.version, mode: active.mode, answers };
    }} />}
    {discoverySession && <p><Link href={discoveryPaths[locale]}>{d.backResults} ←</Link></p>}
    <div className="wizard-controls"><Link href={casePath} onClick={() => { measurement.cancel(store.operation(caseId), locale); account.source(null); store.begin(); controller.current?.abort(); store.set(null); }}>{t.cancel}</Link><Link href={casePath}>{t.information} ↗</Link></div>
  </section>;
}
