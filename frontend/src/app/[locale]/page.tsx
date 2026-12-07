import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Header } from "../../components/header";
import { CaseCards, Footer, Unavailable } from "../../components/catalogue";
import { ApiError, listCases, listCompanies } from "../../lib/api/catalogue";
import { alternates, pageHref } from "../../lib/catalogue";
import { getMessages, isLocale } from "../../lib/i18n";
import { catalogueMessages } from "../../lib/i18n/catalogue";
import Link from "next/link";
import { discoveryMessages, discoveryPaths } from "../../lib/i18n/discovery";

type Props = { params: Promise<{ locale: string }>; searchParams: Promise<Record<string, string | string[] | undefined>> };
export async function generateMetadata({ params, searchParams }: Props): Promise<Metadata> {
  const { locale } = await params;
  if (!isLocale(locale)) return {};
  const t = getMessages(locale);
  let index = false;
  if (process.env.PUBLIC_INDEXING_ENABLED === '1' && Object.keys(await searchParams).length === 0) {
    try { index = (await listCases(locale)).results.some(item => item.indexing_allowed); } catch { index = false; }
  }
  return { title: `${t.headline} | AnspruchRadar`, description: t.intro, robots: { index, follow: index }, alternates: alternates(locale, { de: '/de/', en: '/en/' }) };
}
export default async function Home({ params, searchParams }: Props) {
  const { locale } = await params;
  if (!isLocale(locale)) notFound();
  const t = getMessages(locale);
  const c = catalogueMessages(locale), query = await searchParams;
  const q = typeof query.q === 'string' ? query.q : '';
  let companies, cases, failed = false, invalid = false;
  try {
    if ((query.q !== undefined && typeof query.q !== 'string') || (query.cursor !== undefined && typeof query.cursor !== 'string')) throw new ApiError(400);
    const cursor = typeof query.cursor === 'string' ? query.cursor : '';
    if (q.trim()) companies = await listCompanies(locale, { q, ...(cursor ? { cursor } : {}) });
    else cases = await listCases(locale, cursor ? { cursor } : {});
  } catch (error) { if (!(error instanceof ApiError)) throw error; failed = true; invalid = error.status === 400; }
  return <>
    <Header locale={locale} />
    <main id="content" tabIndex={-1}>
      <section className="hero wrap">
        <div className="hero-copy">
          <p className="eyebrow"><span className="small-line" />{t.eyebrow}</p>
          <h1>{t.headline}</h1>
          <p className="lead">{t.intro}</p>
          <form className="search-form" action={`/${locale}/`} method="get" role="search">
            <label htmlFor="company-search">{c.searchLabel}</label>
            <div className="search-controls"><input type="search" name="q" id="company-search" defaultValue={q} maxLength={200} aria-describedby="search-hint" /><button type="submit" className="primary-link">{c.searchButton} →</button></div>
            <p id="search-hint">{c.searchHint}</p>
          </form>
          <div className="hero-actions">
            <Link className="discovery-entry-link" href={discoveryPaths[locale]}>{discoveryMessages(locale).homeLink} →</Link>
            <a className="text-link" href="#approach">{t.approachLink} ↓</a>
          </div>
          <p className="region"><span aria-hidden="true">◎</span> {t.region}</p>
        </div>
        <aside className="principle-card" aria-labelledby="principle-title">
          <div className="card-top"><span className="card-mark" aria-hidden="true">↗</span><span>{t.principleLabel}</span></div>
          <h2 id="principle-title">{t.principleTitle}</h2>
          <p>{t.principleBody}</p>
          <ul>{t.principles.map((item) => <li key={item}><span aria-hidden="true">✓</span>{item}</li>)}</ul>
        </aside>
      </section>
      <section className="catalogue-results wrap" id="results" aria-labelledby="results-title">
        <div className="section-heading"><h2 id="results-title">{q.trim() ? c.searchResults : c.cases}</h2><p>{c.databaseLimit}</p></div>
        {failed ? <Unavailable locale={locale} retry={pageHref(`/${locale}/`, q ? { q } : {})} invalid={invalid} /> : companies ? <>
          {companies.results.length ? <ul className="company-results">{companies.results.map(company => <li key={company.id}>
            <h3><Link href={company.paths[locale]}>{company.name} →</Link></h3>
            {company.description && <p>{company.description}</p>}
            {company.aliases.length > 0 && <p className="muted">{c.aliases}: {company.aliases.join(' · ')}</p>}
            {company.products.length > 0 && <p className="muted">{c.products}: {company.products.map(product => product.name).join(' · ')}</p>}
          </li>)}</ul> : <p className="empty-state">{c.emptySearch}</p>}
          {companies.next && <a className="pagination" href={pageHref(`/${locale}/`, { q, cursor: companies.next }) + '#results'}>{c.nextPage} →</a>}
        </> : <>
          {cases?.results.length ? <CaseCards cases={cases.results} locale={locale} /> : <p className="empty-state">{c.emptyCases}</p>}
          {cases?.next && <a className="pagination" href={pageHref(`/${locale}/`, { cursor: cases.next }) + '#results'}>{c.nextPage} →</a>}
        </>}
      </section>
      <section className="preparation wrap" aria-label={t.stage}>
        <span className="stage"><span aria-hidden="true" />{t.stage}</span><p>{t.note}</p>
      </section>
      <section id="approach" className="approach wrap">
        <div className="section-heading"><h2>{t.approachTitle}</h2><p>{t.approachIntro}</p></div>
        <ol className="steps">{t.steps.map((step, index) => <li key={step.title}>
          <span className="step-number" aria-hidden="true">0{index + 1}</span>
          <h3>{step.title}</h3><p>{step.text}</p>
        </li>)}</ol>
      </section>
    </main>
    <Footer locale={locale} />
  </>;
}
