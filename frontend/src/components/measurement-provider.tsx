"use client";
import { createContext, useContext, useEffect, useState, useSyncExternalStore, type ReactNode } from 'react';
import { createMeasurementStore, type MeasurementConsent } from '../lib/measurement';
import { useAccountSession } from './account-session';
import type { Locale } from '../lib/i18n';

const Context = createContext<ReturnType<typeof createMeasurementStore> | null>(null);
const locale = (): Locale => document.documentElement.lang === 'en' ? 'en' : 'de';
export function MeasurementProvider({ children, initial, enabled }: { children: ReactNode; initial: MeasurementConsent; enabled: boolean }) {
  const [store] = useState(() => createMeasurementStore(initial, enabled));
  const { me, known } = useAccountSession();
  useEffect(() => {
    if (!enabled) return;
    const refresh = () => { void store.refresh(locale()); };
    const channel = typeof BroadcastChannel !== 'undefined' ? new BroadcastChannel('anspruchradar-privacy') : null;
    if (channel) { channel.onmessage = () => { store.invalidate(); refresh(); }; store.notifier(() => channel.postMessage('choice')); }
    const auth = () => { store.invalidate(); channel?.postMessage('auth'); refresh(); };
    window.addEventListener('focus', refresh);
    window.addEventListener('anspruchradar-auth', auth);
    return () => { window.removeEventListener('focus', refresh); window.removeEventListener('anspruchradar-auth', auth); channel?.close(); store.notifier(() => {}); };
  }, [store, enabled]);
  useEffect(() => {
    if (!enabled || !known) return;
    const expected = me ? `account:${me.id}` : 'browser';
    if (store.snapshot().context !== expected) { store.invalidate(); void store.refresh(locale()); }
  }, [store, enabled, known, me]);
  return <Context.Provider value={store}>{children}</Context.Provider>;
}
export function useMeasurement() {
  const store = useContext(Context); if (!store) throw new Error('Measurement provider missing');
  return { store, ...useSyncExternalStore(store.subscribe, store.snapshot, store.snapshot) };
}
