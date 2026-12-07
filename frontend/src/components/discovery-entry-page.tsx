import type { Metadata } from 'next';
import Link from 'next/link';
import { notFound } from 'next/navigation';
import { alternates, publicUrl } from '../lib/catalogue';
import type { Locale } from '../lib/i18n';
import { discoveryMessages, discoveryPaths } from '../lib/i18n/discovery';
import { CatalogueFrame } from './catalogue';
import { DiscoveryWizard } from './discovery-wizard';

type Props = { params: Promise<{ locale: string }> };
export function discoveryMetadata(locale: Locale): Metadata {
  const t = discoveryMessages(locale);
  return { title: `${t.title} | AnspruchRadar`, description: t.intro, alternates: alternates(locale, discoveryPaths) };
}
export async function DiscoveryEntryPage({ params }: Props, locale: Locale) {
  if ((await params).locale !== locale) notFound();
  const t = discoveryMessages(locale);
  return <CatalogueFrame locale={locale} paths={discoveryPaths}>
    <nav className="breadcrumbs"><Link href={`/${locale}/`}>← {t.catalogue}</Link></nav>
    <p className="eyebrow">AnspruchRadar</p><h1>{t.title}</h1><p className="lead">{t.intro}</p>
    <noscript><p className="notice">{t.noJs}</p><Link href={`/${locale}/`}>{t.catalogue} →</Link></noscript>
    <DiscoveryWizard locale={locale} shareUrl={publicUrl(discoveryPaths[locale])} />
  </CatalogueFrame>;
}
