"use client";
import { createContext, useContext, useEffect, useState, useSyncExternalStore, type ReactNode } from 'react';
import { AccountError, privateRequest, type Me } from '../lib/api/accounts';
import { parseSaveIntent, type SaveIntent, type SavedSource } from '../lib/save-intent';
import type { Locale } from '../lib/i18n';
import { useCheckSession } from './check-session';
import { useDiscoverySession } from './discovery-session';

export type { SaveIntent, SavedSource } from '../lib/save-intent';
export const HANDOFF_KEY = 'anspruchradar:save:v1';
type State = { me: Me | null; known: boolean; pending: SaveIntent | null; source: SavedSource | null; expired: boolean; mailToken: string | null };
const empty: State = { me: null, known: false, pending: null, source: null, expired: false, mailToken: null };
function makeStore() {
  let state = { ...empty }, generation = 0, clearWorking = () => {};
  const listeners = new Set<() => void>();
  const emit = () => listeners.forEach(fn => fn());
  function pending(value: SaveIntent | null) {
    state = { ...state, pending: value, expired: false };
    try { if (value) sessionStorage.setItem(HANDOFF_KEY, JSON.stringify(value)); else sessionStorage.removeItem(HANDOFF_KEY); } catch { /* Tab-memory save still works if storage is unavailable. */ }
    emit();
  }
  return {
    snapshot: () => state, subscribe: (fn: () => void) => { listeners.add(fn); return () => { listeners.delete(fn); }; },
    cleanup: (fn: () => void) => { clearWorking = fn; },
    mailToken: (mailToken: string | null) => { state = { ...state, mailToken }; emit(); },
    pending, source: (source: SavedSource | null) => { state = { ...state, source }; emit(); },
    restore: () => {
      try {
        const raw = sessionStorage.getItem(HANDOFF_KEY); if (!raw) return;
        const value = parseSaveIntent(raw);
        state = { ...state, pending: value }; emit();
      } catch { pending(null); state = { ...state, expired: true }; emit(); }
    },
    reload: async (locale: Locale) => {
      const request = ++generation;
      let me: Me | null;
      try { me = await privateRequest<Me>('preferences/', locale); }
      catch (error) { if (!(error instanceof AccountError) || ![401, 403].includes(error.status)) throw error; me = null; }
      if (request !== generation) return null;
      if (state.me && state.me.id !== me?.id) { pending(null); clearWorking(); state = { ...state, source: null, mailToken: null }; }
      if (state.pending?.owner && state.pending.owner !== me?.id) pending(null);
      state = { ...state, me, known: true }; emit(); return me;
    },
    clear: () => { generation++; pending(null); clearWorking(); state = { ...empty, known: true }; emit(); },
  };
}
const Context = createContext<{ store: ReturnType<typeof makeStore>; enabled: boolean } | null>(null);
export function AccountSessionProvider({ children, enabled, hasSession }: { children: ReactNode; enabled: boolean; hasSession: boolean }) {
  const [store] = useState(makeStore);
  const { store: checks } = useCheckSession(), { store: discovery } = useDiscoverySession();
  useEffect(() => { store.cleanup(() => { checks.begin(); checks.set(null); discovery.clear(); }); }, [store, checks, discovery]);
  useEffect(() => {
    if (!enabled) return;
    store.restore();
    if (hasSession) void store.reload(document.documentElement.lang === 'en' ? 'en' : 'de').catch(() => {});
    const focus = () => { if (store.snapshot().me || store.snapshot().pending) void store.reload(document.documentElement.lang === 'en' ? 'en' : 'de').catch(() => {}); };
    window.addEventListener('focus', focus); return () => window.removeEventListener('focus', focus);
  }, [store, enabled, hasSession]);
  return <Context.Provider value={{ store, enabled }}>{children}</Context.Provider>;
}
export function useAccountSession() {
  const context = useContext(Context); if (!context) throw new Error('Account provider missing');
  return { ...context, ...useSyncExternalStore(context.store.subscribe, context.store.snapshot, () => empty) };
}
