import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { ApiError, getCompany, listCases } from "../lib/api/catalogue";
import { alternates, pageHref, publicUrl } from "../lib/catalogue";
import type { Locale } from "../lib/i18n";
import { catalogueMessages } from "../lib/i18n/catalogue";
import { CaseCards, CatalogueFrame, Unavailable } from "./catalogue";
import { Share } from "./share";
import { WatchCompany } from './watch-company';
import { Breadcrumbs } from './breadcrumbs';

export type EntityProps = { params: Promise<{ locale: string; slug: string }>; searchParams: Promise<Record<string, string | string[] | undefined>> };
async function load(locale: Locale, slug: string) {
  try { return await getCompany(locale, slug); }
  catch (error) { if (error instanceof ApiError && error.status === 404) notFound(); throw error; }
}
export async function companyMetadata(props: EntityProps, locale: Locale): Promise<Metadata> {
  const params = await props.params;
  if (params.locale !== locale) notFound();
  try { const company = await load(locale, params.slug); return {
    title: `${company.name} | AnspruchRadar`, description: company.description || undefined,
    alternates: alternates(locale, company.paths),
    robots: { index: company.indexing_allowed, follow: company.indexing_allowed },
  }; } catch (error) { if (!(error instanceof ApiError)) throw error; return {}; }
}
export async function CompanyPage({ params, searchParams }: EntityProps, locale: Locale) {
  const route = await params;
  if (route.locale !== locale) notFound();
  const t = catalogueMessages(locale), query = await searchParams;
  let company;
  try { company = await load(locale, route.slug); }
  catch (error) { if (!(error instanceof ApiError)) throw error; return <CatalogueFrame locale={locale}><Unavailable locale={locale} retry={`/${locale}/${locale === 'de' ? 'unternehmen' : 'companies'}/${route.slug}/`} /></CatalogueFrame>; }
  let cases, failed = false, invalid = false;
  try {
    if (query.cursor !== undefined && typeof query.cursor !== 'string') throw new ApiError(400);
    cases = await listCases(locale, { company_id: company.id, ...(query.cursor ? { cursor: query.cursor as string } : {}) });
  } catch (error) { if (!(error instanceof ApiError)) throw error; failed = true; invalid = error.status === 400; }
  const path = company.paths[locale];
  return <CatalogueFrame locale={locale} paths={company.paths}>
    <Breadcrumbs locale={locale} name={company.name} path={path} description={company.description} modified={company.updated_at} />
    <p className="eyebrow">{t.companyLabel}</p><h1>{company.name}</h1>
    {company.description && <p className="lead prose">{company.description}</p>}
    <Share locale={locale} url={publicUrl(path)} title={company.name} />
    <WatchCompany id={company.id} locale={locale} />
    {company.aliases.length > 0 && <section className="detail-section"><h2>{t.aliases}</h2><p>{company.aliases.join(' · ')}</p></section>}
    {company.products.length > 0 && <section className="detail-section"><h2>{t.products}</h2><ul>{company.products.map(product => <li key={product.id}>{product.name}{product.legal_entity && <> · {product.legal_entity}</>}</li>)}</ul></section>}
    <section className="detail-section"><h2>{t.cases}</h2>
      {failed ? <Unavailable locale={locale} retry={path} invalid={invalid} /> : cases?.results.length ? <CaseCards cases={cases.results} locale={locale} /> : <p className="empty-state">{t.companyEmpty}</p>}
      <p className="muted">{t.databaseLimit}</p>
      {cases?.next && <a className="pagination" href={pageHref(path, { cursor: cases.next })}>{t.nextPage} →</a>}
    </section>
  </CatalogueFrame>;
}
