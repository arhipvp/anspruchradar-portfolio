import Link from "next/link";
import type { ReactNode } from "react";
import { Header } from "./header";
import { getMessages, type Locale } from "../lib/i18n";
import { catalogueMessages, stateLabel } from "../lib/i18n/catalogue";
import type { Action, CasePreview, Paths } from "../lib/api/catalogue";
import { formatDate } from "../lib/catalogue";
import { privacyMessages, signalPaths } from '../lib/i18n/privacy';
import { MeasurementControls } from './measurement-controls';
import { legalContent, legalKinds, legalPaths } from '../lib/legal';

export function Footer({ locale }: { locale: Locale }) {
  const t = getMessages(locale);
  return <footer className="site-footer wrap"><span>{t.footer}</span><p>{t.limit}</p>{legalKinds.map(kind => <Link key={kind} href={legalPaths[kind][locale]}>{legalContent(locale, kind).title}</Link>)}{process.env.SIGNALS_ENABLED === '1' && <Link href={signalPaths[locale]}>{privacyMessages(locale).signal}</Link>}{process.env.ANALYTICS_ENABLED === '1' && <MeasurementControls locale={locale} />}</footer>;
}
export function CatalogueFrame({ locale, paths, children }: { locale: Locale; paths?: Paths; children: ReactNode }) {
  return <><Header locale={locale} paths={paths} /><main id="content" tabIndex={-1} className="wrap catalogue-page">{children}</main><Footer locale={locale} /></>;
}
export function Unavailable({ locale, retry, invalid = false }: { locale: Locale; retry: string; invalid?: boolean }) {
  const t = getMessages(locale), c = catalogueMessages(locale);
  return <section className="service-notice" role="status" data-testid="service-unavailable">
    <h2>{invalid ? t.errorTitle : t.unavailableTitle}</h2><p>{invalid ? c.invalid : t.unavailableBody}</p>
    <a href={invalid ? `/${locale}/` : retry}>{invalid ? t.backHome : t.retry} ↗</a>
  </section>;
}
export function CaseCards({ cases, locale }: { cases: CasePreview[]; locale: Locale }) {
  const t = catalogueMessages(locale);
  return <div className="case-grid">{cases.map(item => <article className="case-card" key={item.id}>
    <p className="eyebrow">{item.companies.map(company => company.name).join(' · ')}</p>
    <h3><Link href={item.paths[locale]}>{item.title}</Link></h3><p>{item.summary}</p>
    <dl className="card-facts">
      <div><dt>{t.process}</dt><dd>{stateLabel(t.processStates, item.process_status)}</dd></div>
      <div><dt>{t.action}</dt><dd>{item.actions.map(action => stateLabel(t.actionStates, action.state)).join(' · ') || t.actionStates.unknown}</dd></div>
      <div><dt>{t.freshness}</dt><dd>{stateLabel(t.freshStates, item.source_freshness)}</dd></div>
      <div><dt>{t.review}</dt><dd>{formatDate(item.reviewed_at, locale)}</dd></div>
    </dl>
    <Link className="text-link" href={item.paths[locale]}>{t.caseLink} <span aria-hidden="true">→</span></Link>
  </article>)}</div>;
}
export function ActionDetails({ action, locale }: { action: Action; locale: Locale }) {
  const t = catalogueMessages(locale);
  return <article className="action-card">
    <h3>{action.label}</h3><p className="status-tag" data-state={action.state}>{stateLabel(t.actionStates, action.state)}</p>
    {action.deadlines.length ? <ul className="deadlines">{action.deadlines.map((deadline, index) => <li key={index}>
      <strong>{t.deadline}: </strong><time dateTime={deadline.date ?? deadline.instant ?? undefined}>{formatDate(deadline.date ?? deadline.instant, locale, deadline.timezone, deadline.precision === 'instant')}</time>
      <span> · {deadline.timezone}</span>
      {deadline.precision === 'date' && <p>{t.dateOnly}</p>}
      {deadline.state === 'today' && <p className="caution">{t.todayNotice}</p>}
      {deadline.state === 'expired' && <p className="caution">{t.actionStates.expired}</p>}
    </li>)}</ul> : <p>{t.unknownDate}</p>}
    {action.official_url ? <a className="primary-link" href={action.official_url} rel="noreferrer">{t.officialLink} ↗</a> : <p>{t.noActiveLink}</p>}
  </article>;
}
