import Link from "next/link";
import { getMessages, type Locale } from "../lib/i18n";
import { AccountNav } from './account-nav';

export function Header({ locale, paths = { de: "/de/", en: "/en/" } }: { locale: Locale; paths?: Record<Locale, string> }) {
  const t = getMessages(locale);
  return <>
    <a className="skip-link" href="#content">{t.skip}</a>
    <header className="site-header wrap">
      <Link className="brand" href={`/${locale}/`} aria-label={`AnspruchRadar — ${t.home}`}>
        <svg aria-hidden="true" viewBox="0 0 36 36" width="36" height="36" fill="none">
          <circle cx="18" cy="18" r="15" stroke="currentColor" strokeWidth="1.6" />
          <circle cx="18" cy="18" r="8" stroke="currentColor" strokeWidth="1.3" />
          <path d="M18 18 29 7M18 3v4M3 18h4M18 29v4M29 18h4" stroke="currentColor" strokeWidth="1.6" />
          <circle cx="18" cy="18" r="2.5" fill="currentColor" />
        </svg>
        <span>Anspruch<span className="brand-light">Radar</span></span>
      </Link>
      <div className="header-side"><nav className="languages" aria-label={t.language}>
        <Link href={paths.de} hrefLang="de" lang="de" prefetch={false} aria-current={locale === "de" ? "page" : undefined}>DE</Link>
        <span aria-hidden="true">/</span>
        <Link href={paths.en} hrefLang="en" lang="en" prefetch={false} aria-current={locale === "en" ? "page" : undefined}>EN</Link>
      </nav><AccountNav locale={locale} /></div>
    </header>
  </>;
}
