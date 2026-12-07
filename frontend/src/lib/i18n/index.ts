import de from "../../messages/de.json" with { type: "json" };
import en from "../../messages/en.json" with { type: "json" };

export const locales = ["de", "en"] as const;
export type Locale = (typeof locales)[number];
export type Messages = typeof de;
const dictionaries: Record<Locale, Messages> = { de, en };
export function isLocale(value: string): value is Locale {
  return locales.some((locale) => locale === value);
}
export function getMessages(locale: Locale): Messages { return dictionaries[locale]; }
export function localeFromPath(path: string): Locale {
  const candidate = path.split("/")[1] ?? "";
  return isLocale(candidate) ? candidate : "de";
}
