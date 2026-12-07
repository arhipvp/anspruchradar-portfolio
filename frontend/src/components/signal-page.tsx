import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import type { Locale } from '../lib/i18n';
import { alternates } from '../lib/catalogue';
import { privacyMessages, signalPaths } from '../lib/i18n/privacy';
import { CatalogueFrame } from './catalogue';
import { SignalForm } from './signal-form';

export const signalMetadata = (locale: Locale): Metadata => ({ title: `${privacyMessages(locale).signal} | AnspruchRadar`, alternates: alternates(locale, signalPaths) });
export async function SignalPage({ params, locale }: { params: Promise<{ locale: string }>; locale: Locale }) {
  if (process.env.SIGNALS_ENABLED !== '1' || (await params).locale !== locale) notFound();
  const t = privacyMessages(locale);
  return <CatalogueFrame locale={locale} paths={signalPaths}><h1>{t.signal}</h1><p className="lead">{t.signalIntro}</p><noscript><p>{locale === 'de' ? 'Zum Senden ist JavaScript erforderlich.' : 'JavaScript is required to send a report.'}</p></noscript><SignalForm locale={locale} /></CatalogueFrame>;
}
