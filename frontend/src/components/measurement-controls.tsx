"use client";
import { useEffect, useRef, useState } from 'react';
import type { Locale } from '../lib/i18n';
import { measurementMessages } from '../lib/i18n/measurement';
import { useMeasurement } from './measurement-provider';
import { NOTICE_VERSION } from '../lib/measurement';
import Link from 'next/link';
import { legalPaths, legalContent } from '../lib/legal';

export function MeasurementControls({ locale }: { locale: Locale }) {
  const state = useMeasurement(), t = measurementMessages(locale), alert = useRef<HTMLParagraphElement>(null);
  useEffect(() => { if (state.error) alert.current?.focus(); }, [state.error]);
  return <details className="measurement-controls" aria-busy={state.busy} onToggle={event => { if (event.currentTarget.open) void state.store.refresh(locale, true); }}>
    <summary>{t.title}</summary><p>{t.intro} <Link href={legalPaths.privacy[locale]}>{legalContent(locale, 'privacy').title}</Link>.</p><p>{state.context === 'browser' ? t.browser : t.account}</p>
    <p role="status">{state.allowed ? t.on : t.off}{!state.enabled && <> {t.paused}</>}</p>
    {state.withdrawal_pending && <p role="status">{t.pending}</p>}
    {state.erasure_pending && <p role="status">{t.erasure}</p>}
    {state.error && <p role="alert" tabIndex={-1} ref={alert}>{state.error === 'NOTICE_CHANGED' ? t.noticeChanged : state.error === 'ACCOUNT_CHANGED' ? t.changed : state.error === 'CONSENT_CHANGED' ? t.consentChanged : t.unavailable}</p>}
    <div className="wizard-controls">
      {!state.known && <button type="button" disabled={state.busy} onClick={() => void state.store.refresh(locale, true)}>{t.retry}</button>}
      {state.error === 'NOTICE_CHANGED' || state.notice_version !== NOTICE_VERSION ? <button type="button" onClick={() => location.reload()}>{t.reload}</button> : state.known && !state.allowed && state.enabled && <AllowStatistics key={`${state.context}:${state.revision}`} locale={locale} />}
      <button type="button" disabled={state.busy} onClick={() => void state.store.choose(false, locale)}>{state.allowed || state.withdrawal_pending ? t.revoke : t.deny}</button>
    </div><p>{t.future}</p>
  </details>;
}

function AllowStatistics({ locale }: { locale: Locale }) {
  const state = useMeasurement(), t = measurementMessages(locale), [adult, setAdult] = useState(false);
  return <div className="statistics-choice"><label className="account-declaration"><input type="checkbox" checked={adult} onChange={event => setAdult(event.target.checked)} />{t.adult}</label><button type="button" disabled={state.busy || !adult} onClick={() => void state.store.choose(true, locale, adult)}>{t.allow}</button></div>;
}
