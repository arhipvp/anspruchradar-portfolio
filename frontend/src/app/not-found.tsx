import Link from "next/link";
import { headers } from "next/headers";
import { Header } from "../components/header";
import { getMessages, isLocale } from "../lib/i18n";

export default async function NotFound() {
  const value = (await headers()).get("x-anspruchradar-locale") ?? "de";
  const locale = isLocale(value) ? value : "de";
  const t = getMessages(locale);
  return <><Header locale={locale} /><main id="content" tabIndex={-1} className="error-page wrap">
    <p className="eyebrow">404</p><h1>{t.notFoundTitle}</h1><p className="lead">{t.notFoundBody}</p>
    <Link className="primary-link" href={`/${locale}/`}>{t.backHome}<span aria-hidden="true">↗</span></Link>
  </main></>;
}
