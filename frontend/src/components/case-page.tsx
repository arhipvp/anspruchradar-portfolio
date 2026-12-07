import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { ApiError, getCase } from "../lib/api/catalogue";
import { alternates, formatDate, pageHref, publicUrl } from "../lib/catalogue";
import type { Locale } from "../lib/i18n";
import { catalogueMessages, stateLabel } from "../lib/i18n/catalogue";
import { checkMessages } from "../lib/i18n/checks";
import { ActionDetails, CatalogueFrame, Unavailable } from "./catalogue";
import type { EntityProps } from "./company-page";
import { Share } from "./share";
import { Breadcrumbs } from './breadcrumbs';

async function load(locale: Locale, slug: string, cursor = "") {
  try { return await getCase(locale, slug, cursor); }
  catch (error) { if (error instanceof ApiError && error.status === 404) notFound(); throw error; }
}
export async function caseMetadata(props: EntityProps, locale: Locale): Promise<Metadata> {
  const params = await props.params;
  if (params.locale !== locale) notFound();
  try { const item = await load(locale, params.slug); return {
    title: `${item.title} | AnspruchRadar`, description: item.summary, alternates: alternates(locale, item.paths),
    robots: { index: item.indexing_allowed, follow: item.indexing_allowed },
  }; } catch (error) { if (!(error instanceof ApiError)) throw error; return {}; }
}
export async function CasePage({ params, searchParams }: EntityProps, locale: Locale) {
  const route = await params;
  if (route.locale !== locale) notFound();
  const t = catalogueMessages(locale), query = await searchParams;
  let item;
  try {
    if (query.cursor !== undefined && typeof query.cursor !== 'string') throw new ApiError(400);
    item = await load(locale, route.slug, query.cursor as string | undefined);
  } catch (error) { if (!(error instanceof ApiError)) throw error; return <CatalogueFrame locale={locale}><Unavailable locale={locale} retry={`/${locale}/${locale === 'de' ? 'faelle' : 'cases'}/${route.slug}/`} invalid={error.status === 400} /></CatalogueFrame>; }
  const path = item.paths[locale];
  return <CatalogueFrame locale={locale} paths={item.paths}>
    <Breadcrumbs locale={locale} name={item.title} path={path} description={item.summary} modified={item.updated_at} />
    <p className="eyebrow">{item.check_available ? checkMessages(locale).start : t.information}</p><h1>{item.title}</h1><p className="lead prose">{item.summary}</p>
    {item.check_available && <p><Link className="primary-link" href={path + (locale === 'de' ? 'pruefen/' : 'check/')}>{checkMessages(locale).start} →</Link></p>}
    <Share locale={locale} url={publicUrl(path)} title={item.title} />
    <dl className="case-status">
      <div><dt>{t.process}</dt><dd>{stateLabel(t.processStates, item.process_status)}</dd></div>
      <div><dt>{t.confirmation}</dt><dd>{stateLabel(t.confirmations, item.confirmation)}</dd></div>
      <div><dt>{t.freshness}</dt><dd>{stateLabel(t.freshStates, item.source_freshness)}</dd></div>
      <div><dt>{t.review}</dt><dd>{formatDate(item.reviewed_at, locale, 'Europe/Berlin', true)} · Europe/Berlin</dd></div>
      <div><dt>{t.reviewDue}</dt><dd>{formatDate(item.review_due_at, locale, 'Europe/Berlin', true)} · Europe/Berlin</dd></div>
    </dl>
    {item.source_freshness !== 'fresh' && <p className="notice">{t.staleNotice}</p>}
    <section className="detail-section"><h2>{t.context}</h2><ul>{item.companies.map(company => <li key={company.id}><Link href={company.paths[locale]}>{company.name}</Link></li>)}</ul>
      {item.products.length > 0 && <><h3>{t.products}</h3><ul>{item.products.map(product => <li key={product.id}>{product.name}</li>)}</ul></>}
      {item.legal_entities.length > 0 && <><h3>{t.legalEntities}</h3><ul>{item.legal_entities.map(entity => <li key={entity.id}>{entity.name}</li>)}</ul></>}
    </section>
    <section className="detail-section prose"><h2>{t.conditions}</h2><p>{item.conditions}</p></section>
    <section className="detail-section prose"><h2>{t.limitations}</h2><p>{item.limitations}</p></section>
    <section className="detail-section prose"><h2>{t.nextStep}</h2><p>{item.next_step}</p></section>
    <section className="detail-section"><h2>{t.action}</h2>
      {item.actions.length ? item.actions.map((action, index) => <ActionDetails action={action} locale={locale} key={index} />) : <p>{t.noActiveLink}</p>}
      <p className="muted">{t.deadlineNotice}</p>
    </section>
    <section className="detail-section" id="sources"><h2>{t.sources}</h2><ul className="source-list">{item.sources.map((source, index) => <li key={index}>
      <h3><a href={source.url} rel="noreferrer">{source.publisher} ↗</a></h3><p className="source-url">{source.url}</p>
      <dl className="card-facts">
        <div><dt>{t.sourceAccess}</dt><dd>{stateLabel(t.accessStates, source.access)}</dd></div>
        <div><dt>{t.readAt}</dt><dd>{formatDate(source.read_at, locale)}</dd></div>
        {source.page_date && <div><dt>{t.pageDate}</dt><dd>{formatDate(source.page_date, locale)}</dd></div>}
        {source.event_date && <div><dt>{t.eventDate}</dt><dd>{formatDate(source.event_date, locale)}</dd></div>}
      </dl>
    </li>)}</ul></section>
    <section className="detail-section" id="events"><h2>{t.history}</h2>
      {item.events.results.length ? <ol className="timeline">{item.events.results.map(event => <li key={event.id} id={`event-${event.id}`}>
        <p className="muted">{t.eventDate}: <time dateTime={event.event_date}>{formatDate(event.event_date, locale)}</time></p>
        <h3>{event.title}</h3>{event.withdrawn && <p className="notice">{locale === 'de' ? 'Dieses Ereignis wurde zurückgezogen. Der Eintrag bleibt als historische Aufzeichnung erhalten.' : 'This event was withdrawn. This entry is retained as a historical record.'}</p>}<p className="prose">{event.summary}</p><p className="muted">{t.confirmedAt}: {formatDate(event.confirmed_at, locale)}</p>
      </li>)}</ol> : <p>{t.noEvents}</p>}
      {item.events.next && <a className="pagination" href={pageHref(path, { cursor: item.events.next }) + '#events'}>{t.nextPage} →</a>}
    </section>
  </CatalogueFrame>;
}
