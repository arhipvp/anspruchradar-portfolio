import type { Locale } from './i18n';
import content from '../content/legal.json' with { type: 'json' };

export const legalKinds = ['notice', 'privacy', 'terms'] as const;
export type LegalKind = typeof legalKinds[number];
export const legalPaths: Record<LegalKind, Record<Locale, string>> = {
  notice: { de: '/de/impressum/', en: '/en/legal-notice/' },
  privacy: { de: '/de/datenschutz/', en: '/en/privacy/' },
  terms: { de: '/de/nutzungsbedingungen/', en: '/en/terms/' },
};
export const legalContent = (locale: Locale, kind: LegalKind) => content[locale][kind];
export const legalDate = content.updated;
