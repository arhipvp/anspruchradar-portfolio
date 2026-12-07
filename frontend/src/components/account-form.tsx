"use client";
import { useEffect, useRef, useState, useSyncExternalStore, type FormEvent } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { accountError, authRequest, type AuthReply } from '../lib/api/accounts';
import { accountMessages, accountPath, radarPath, safeReturn, type AuthPageKind } from '../lib/i18n/accounts';
import type { Locale } from '../lib/i18n';
import { useAccountSession } from './account-session';

type Props = { locale: Locale; kind: AuthPageKind; returnTo: string };
export function AccountForm(props: Props) {
  const interactive = useSyncExternalStore(() => () => {}, () => true, () => false);
  return interactive ? <AccountFormContent {...props} /> : null;
}
function AccountFormContent({ locale, kind, returnTo }: Props) {
  const t = accountMessages(locale), router = useRouter(), { store, me, pending } = useAccountSession();
  const [email, setEmail] = useState(''), [password, setPassword] = useState(''), [confirmation, setConfirmation] = useState('');
  const [key, setKey] = useState(''), [busy, setBusy] = useState(false);
  const [error, setError] = useState(''), [notice, setNotice] = useState('');
  const [declaration, setDeclaration] = useState(false);
  const controller = useRef<AbortController | null>(null), generation = useRef(0), alert = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const requests = generation;
    let active = true;
    const captureKey = () => {
      if (!active) return;
      const fragment = new URLSearchParams(window.location.hash.slice(1));
      if (fragment.has('key')) { setKey(fragment.get('key') ?? ''); history.replaceState(null, '', location.pathname + location.search); }
    };
    void Promise.resolve().then(captureKey);
    window.addEventListener('hashchange', captureKey);
    return () => { active = false; window.removeEventListener('hashchange', captureKey); requests.current++; controller.current?.abort(); };
  }, [locale]);
  useEffect(() => { if (error) alert.current?.focus(); }, [error]);
  useEffect(() => {
    if (me && pending && !key && !window.location.hash.includes('key=') && (kind === 'login' || kind === 'verify')) {
      router.replace(radarPath(locale, 'checks')); router.refresh();
    }
  }, [me, pending, key, kind, returnTo, locale, router]);
  async function run(action?: 'resend', event?: FormEvent) {
    event?.preventDefault(); if (busy) return;
    if (!action && (kind === 'signup' || kind === 'reset' && key) && password !== confirmation) { setError(t.invalid); return; }
    controller.current?.abort(); const abort = new AbortController(); controller.current = abort;
    const request = ++generation.current, timeout = setTimeout(() => abort.abort(), 8000);
    setBusy(true); setError(''); setNotice('');
    try {
      let response: AuthReply;
      if (action === 'resend') response = await authRequest('auth/email/verify/resend', locale, 'POST', {}, abort.signal);
      else if (kind === 'login' || kind === 'signup') response = await authRequest(`auth/${kind === 'login' ? 'login' : 'signup'}`, locale, 'POST', { email, password }, abort.signal, declaration);
      else if (kind === 'verify') response = await authRequest('auth/email/verify', locale, 'POST', { key }, abort.signal);
      else response = await authRequest(`auth/password/${key ? 'reset' : 'request'}`, locale, 'POST', key ? { key, password } : { email }, abort.signal);
      if (request !== generation.current || abort.signal.aborted) return;
      setPassword(''); setConfirmation('');
      const flows = response.data?.flows ?? [];
      if (response.meta?.is_authenticated) {
        const me = await store.reload(locale);
        if (request !== generation.current || abort.signal.aborted) return;
        const target = pending ? radarPath(locale, 'checks') : safeReturn(returnTo, locale);
        router.replace(target.startsWith('/staff/') && !me?.is_staff ? radarPath(locale) : target); router.refresh();
      } else if (kind === 'signup' || kind === 'login' && flows.some(flow => flow.id === 'verify_email')) {
        router.push(accountPath(locale, 'verify') + '?next=' + encodeURIComponent(safeReturn(returnTo, locale)));
      } else setNotice(kind === 'verify' && !action ? t.verified : t.sent);
    } catch (caught) { if (request === generation.current) setError(accountError(caught, locale)); }
    finally { clearTimeout(timeout); if (request === generation.current) setBusy(false); }
  }
  return <section className="account-form" aria-busy={busy}>
    {error && <div role="alert" className="notice" tabIndex={-1} ref={alert}>{error}</div>}{notice && <p role="status">{notice}</p>}
    <form method="post" onSubmit={event => void run(undefined, event)}><fieldset disabled={busy}>
        {(kind === 'login' || kind === 'signup' || kind === 'reset' && !key) && <label>{t.email}<input name="email" type="email" autoComplete="email" value={email} onChange={event => setEmail(event.target.value)} required maxLength={254} /></label>}
        {(kind === 'login' || kind === 'signup' || kind === 'reset' && key) && <label>{kind === 'reset' ? t.newPassword : t.password}<input name="password" type="password" autoComplete={kind === 'login' ? 'current-password' : 'new-password'} value={password} onChange={event => setPassword(event.target.value)} minLength={12} required /></label>}
        {(kind === 'signup' || kind === 'reset' && key) && <label>{t.confirmPassword}<input name="password-confirm" type="password" autoComplete="new-password" value={confirmation} onChange={event => setConfirmation(event.target.value)} minLength={12} required /></label>}
        {kind === 'signup' && <><label className="account-declaration"><input name="account-declaration" type="checkbox" checked={declaration} onChange={event => setDeclaration(event.target.checked)} required /><span>{t.adultDeclaration} <Link href={`/${locale}/${locale === 'de' ? 'nutzungsbedingungen' : 'terms'}/`}>{t.terms}</Link>.</span></label><p>{t.privacyRead} <Link href={`/${locale}/${locale === 'de' ? 'datenschutz' : 'privacy'}/`}>{t.privacy}</Link>.</p></>}
        {kind === 'verify' && <p>{t.verifyIntro}</p>}
      {(kind !== 'verify' || key) && <button className="primary-link" type="submit">{kind === 'verify' ? t.verify : t.submit}</button>}
    </fieldset></form>
    {kind === 'verify' && <button type="button" disabled={busy} onClick={() => void run('resend')}>{t.resend}</button>}
    {(busy || pending) && <button type="button" onClick={() => { generation.current++; controller.current?.abort(); setBusy(false); if (pending) { store.pending(null); router.push(`/${locale}/`); } }}>{t.cancel}</button>}
    <nav className="wizard-controls">{(['login', 'signup', 'reset'] as const).filter(value => value !== kind).map(value => <Link key={value} href={accountPath(locale, value) + '?next=' + encodeURIComponent(safeReturn(returnTo, locale))}>{t[value]}</Link>)}</nav>
  </section>;
}
