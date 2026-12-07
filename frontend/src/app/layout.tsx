import type { Metadata } from "next";
import { cookies, headers } from "next/headers";
import { isLocale } from "../lib/i18n";
import { DocumentLanguage } from "../components/document-language";
import { CheckSessionProvider } from "../components/check-session";
import { DiscoverySessionProvider } from "../components/discovery-session";
import { AccountSessionProvider } from "../components/account-session";
import { MeasurementProvider } from '../components/measurement-provider';
import { initialMeasurement } from '../lib/measurement-server';
import "./globals.css";

export const metadata: Metadata = {
  title: "AnspruchRadar", robots: { index: false, follow: false }
};
export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const value = (await headers()).get("x-anspruchradar-locale") ?? "de";
  const locale = isLocale(value) ? value : "de";
  const hasSession = (await cookies()).has('sessionid');
  const measurementsEnabled = process.env.ANALYTICS_ENABLED === '1';
  const measurement = await initialMeasurement(measurementsEnabled, locale);
  return <html lang={locale}><body><DocumentLanguage /><CheckSessionProvider><DiscoverySessionProvider><AccountSessionProvider enabled={process.env.ACCOUNTS_ENABLED === '1'} hasSession={hasSession}><MeasurementProvider enabled={measurementsEnabled} initial={measurement}>{children}</MeasurementProvider></AccountSessionProvider></DiscoverySessionProvider></CheckSessionProvider></body></html>;
}
