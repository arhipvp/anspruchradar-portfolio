import type { Metadata } from 'next';
import Link from 'next/link';
import { notFound } from 'next/navigation';
import { ApiError, getCase, type Paths } from '../lib/api/catalogue';
import { alternates, publicUrl } from '../lib/catalogue';
import type { Locale } from '../lib/i18n';
import { checkMessages } from '../lib/i18n/checks';
import { CatalogueFrame, Unavailable } from './catalogue';
import type { EntityProps } from './company-page';
import { CheckWizard } from './check-wizard';

export const checkPaths = (paths: Paths): Paths => ({ de: paths.de + 'pruefen/', en: paths.en + 'check/' });
async function load(locale: Locale, slug: string) {
  try {
    const item = await getCase(locale, slug);
    if (!item.check_available) notFound();
    return item;
  } catch (error) { if (error instanceof ApiError && error.status === 404) notFound(); throw error; }
}
export async function checkMetadata(props: EntityProps, locale: Locale): Promise<Metadata> {
  const route = await props.params;
  if (route.locale !== locale) notFound();
  try {
    const item = await load(locale, route.slug);
    return { title: `${checkMessages(locale).start} | ${item.title}`, description: checkMessages(locale).intro,
      alternates: alternates(locale, checkPaths(item.paths)) };
  } catch (error) { if (!(error instanceof ApiError)) throw error; return {}; }
}
export async function CheckEntryPage(props: EntityProps, locale: Locale) {
  const route = await props.params;
  if (route.locale !== locale) notFound();
  const t = checkMessages(locale);
  let item;
  try { item = await load(locale, route.slug); }
  catch (error) {
    if (!(error instanceof ApiError)) throw error;
    return <CatalogueFrame locale={locale}><Unavailable locale={locale} retry={`/${locale}/${locale === 'de' ? 'faelle' : 'cases'}/${route.slug}/${locale === 'de' ? 'pruefen' : 'check'}/`} /></CatalogueFrame>;
  }
  const paths = checkPaths(item.paths);
  return <CatalogueFrame locale={locale} paths={paths}>
    <nav className="breadcrumbs"><Link href={item.paths[locale]}>← {t.information}</Link></nav>
    <p className="eyebrow">{t.start}</p><h1>{item.title}</h1><p className="lead">{t.intro}</p>
    {item.source_freshness !== 'fresh' && <p className="notice">{t.stale}</p>}
    <noscript><p className="notice">{t.noJs}</p><Link href={item.paths[locale] + '#sources'}>{t.sources} ↗</Link></noscript>
    <CheckWizard caseId={item.id} locale={locale} casePath={item.paths[locale]} checkPath={paths[locale]} shareUrl={publicUrl(item.paths[locale])} />
  </CatalogueFrame>;
}
