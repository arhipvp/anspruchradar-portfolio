"use client";
import { useParams } from "next/navigation";
import { getMessages, isLocale } from "../../lib/i18n";

export default function ErrorPage({ reset }: { reset: () => void }) {
  const { locale } = useParams<{ locale: string }>();
  const t = getMessages(isLocale(locale) ? locale : "de");
  return <main id="content" className="error-page wrap"><h1>{t.errorTitle}</h1>
    <p className="lead">{t.errorBody}</p><button className="primary-link" onClick={reset}>{t.retry}</button>
  </main>;
}
