import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import { CatalogueFrame } from '../../../components/catalogue';
import { Breadcrumbs } from '../../../components/breadcrumbs';
import { alternates, formatDate } from '../../../lib/catalogue';
import { isLocale } from '../../../lib/i18n';
import { legalContent, legalDate, legalKinds, legalPaths } from '../../../lib/legal';

type Props = { params: Promise<{ locale: string; legal: string }> };
async function selected(props: Props) {
  const { locale, legal } = await props.params;
  if (!isLocale(locale)) notFound();
  const kind = legalKinds.find(key => legalPaths[key][locale] === `/${locale}/${legal}/`);
  if (!kind) notFound();
  return { locale, kind, content: legalContent(locale, kind), paths: legalPaths[kind] };
}
export async function generateMetadata(props: Props): Promise<Metadata> {
  const { locale, content, paths } = await selected(props);
  return { title: `${content.title} | AnspruchRadar`, description: content.intro, alternates: alternates(locale, paths), robots: { index: false, follow: false } };
}
export default async function LegalPage(props: Props) {
  const { locale, content, paths } = await selected(props);
  return <CatalogueFrame locale={locale} paths={paths}>
    <Breadcrumbs locale={locale} name={content.title} path={paths[locale]} description={content.intro} modified={legalDate} />
    {process.env.PUBLIC_MODE !== '1' && <p className="notice">{locale === 'de' ? 'Interner Entwurf zur Freigabe. Die öffentliche Nutzung ist noch nicht eröffnet.' : 'Internal draft for approval. Public use has not opened.'}</p>}
    <h1>{content.title}</h1><p className="lead">{content.intro}</p><p>{locale === 'de' ? 'Stand' : 'Updated'}: <time dateTime={legalDate}>{formatDate(legalDate, locale)}</time></p>
    {content.sections.map(section => <section className="detail-section prose" key={section.title}><h2>{section.title}</h2>{section.paragraphs.map((paragraph, index) => <p key={index}>{paragraph}</p>)}</section>)}
    <p><a href="mailto:support@anspruchradar.example.org">support@anspruchradar.example.org</a></p>
  </CatalogueFrame>;
}
