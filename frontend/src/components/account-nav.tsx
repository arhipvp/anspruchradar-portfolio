"use client";
import Link from 'next/link';
import type { Locale } from '../lib/i18n';
import { accountMessages, accountPath, radarPath } from '../lib/i18n/accounts';
import { useAccountSession } from './account-session';
export function AccountNav({ locale }: { locale: Locale }) {
  const { enabled, me } = useAccountSession(), t = accountMessages(locale);
  return enabled ? <Link className="account-link" href={me ? radarPath(locale) : accountPath(locale, 'login')} prefetch={false}>{me ? t.radar : t.login}</Link> : null;
}
