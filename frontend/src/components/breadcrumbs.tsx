import Link from 'next/link';
import { publicUrl } from '../lib/catalogue';
import type { Locale } from '../lib/i18n';

export function Breadcrumbs({ locale, name, path, description, modified }: { locale: Locale; name: string; path: string; description: string; modified: string }) {
  const home = locale === 'de' ? 'Suche' : 'Search';
  const data = { '@context': 'https://schema.org', '@graph': [
    { '@type': 'WebPage', url: publicUrl(path), name, ...(description ? { description } : {}), inLanguage: locale, dateModified: modified },
    { '@type': 'BreadcrumbList', itemListElement: [
      { '@type': 'ListItem', position: 1, name: home, item: publicUrl(`/${locale}/`) },
      { '@type': 'ListItem', position: 2, name, item: publicUrl(path) },
    ] },
  ] };
  return <><nav className="breadcrumbs" aria-label={locale === 'de' ? 'Brotkrümelnavigation' : 'Breadcrumbs'}><ol><li><Link href={`/${locale}/`}>{home}</Link></li><li aria-current="page">{name}</li></ol></nav><script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(data).replace(/</g, '\\u003c') }} /></>;
}
