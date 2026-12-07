import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import Link from 'next/link';
import type { Locale } from '../lib/i18n';
import { notificationMessages } from '../lib/i18n/notifications';
import { alternates } from '../lib/catalogue';
import { CatalogueFrame } from './catalogue';
import { EmailUnsubscribe } from './email-unsubscribe';

const paths = { de: '/de/benachrichtigungen/abbestellen/', en: '/en/notifications/unsubscribe/' };
export function unsubscribeMetadata(locale: Locale): Metadata { return { title: `${notificationMessages(locale).unsubscribe} | AnspruchRadar`, alternates: alternates(locale, paths), referrer: 'no-referrer' }; }
export async function UnsubscribePage({ params, locale }: { params: Promise<{ locale: string }>; locale: Locale }) {
  if (process.env.ACCOUNTS_ENABLED !== '1' || (await params).locale !== locale) notFound();
  const t = notificationMessages(locale);
  return <CatalogueFrame locale={locale} paths={paths}><h1>{t.unsubscribe}</h1><p className="lead">{t.unsubscribeIntro}</p><noscript><p>{locale === 'de' ? 'Für die Bestätigung ist JavaScript erforderlich. Im Radar können Sie Ihre Auswahl ebenfalls ändern.' : 'Confirmation requires JavaScript. You can also change your choices in Radar.'}</p><Link href={`/${locale}/radar/`}>{t.settings}</Link></noscript><EmailUnsubscribe locale={locale} /></CatalogueFrame>;
}
