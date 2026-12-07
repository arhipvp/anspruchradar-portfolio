import type { Locale } from "./i18n";

export function publicUrl(path: string) {
  const origin = new URL(process.env.PUBLIC_ORIGIN ?? "http://localhost:8080");
  if (!['http:', 'https:'].includes(origin.protocol) || origin.username || origin.password || origin.pathname !== '/' || origin.search || origin.hash) {
    throw new Error("PUBLIC_ORIGIN must be an HTTP(S) origin without credentials, path or query");
  }
  return new URL(path, origin).href;
}
export function alternates(locale: Locale, paths: Record<Locale, string>) {
  return { canonical: publicUrl(paths[locale]), languages: { de: publicUrl(paths.de), en: publicUrl(paths.en) } };
}
export function formatDate(value: string | null, locale: Locale, timeZone = "Europe/Berlin", instant = false) {
  if (!value) return '—';
  return new Intl.DateTimeFormat(locale === 'de' ? 'de-DE' : 'en-GB', {
    dateStyle: 'medium', ...(instant ? { timeStyle: 'short' as const } : {}),
    timeZone: value.length === 10 ? 'UTC' : timeZone,
  }).format(new Date(value.length === 10 ? `${value}T12:00:00Z` : value));
}
export function pageHref(path: string, params: Record<string, string>) {
  return `${path}?${new URLSearchParams(params)}`;
}
