"use client";
import { createContext, useContext, useState, useSyncExternalStore, type ReactNode } from 'react';
import type { CheckError, Answers } from '../lib/api/checks';
import type { DiscoveryResponse, Handoff, DiscoveryOption } from '../lib/api/discovery';
import type { Locale } from '../lib/i18n';

export type DiscoverySession = {
  version: string; answers: Answers; response: DiscoveryResponse; locale: Locale;
  editing: string | null; drafts: Record<string, unknown>; cursor: string | null;
  optionLists: Record<string, { rows: DiscoveryOption[]; next: string | null; q: string }>;
  knownOptions: Record<string, Record<string, DiscoveryOption>>;
};
export type PendingHandoff = Handoff & { answers: Answers; confirmed: boolean; locale: Locale };
type Snapshot = { session: DiscoverySession | null; handoff: PendingHandoff | null; pending: boolean; error: CheckError | null; notice: string };
const empty: Snapshot = { session: null, handoff: null, pending: false, error: null, notice: '' };
function makeStore() {
  let value: Snapshot = { ...empty }, generation = 0;
  const listeners = new Set<() => void>();
  let operation: string | null = null;
  function emit() { listeners.forEach(listener => listener()); }
  return {
    get: () => value.session, snapshot: () => value, generation: () => generation,
    operation: () => operation ?? (operation = crypto.randomUUID()),
    getHandoff: () => value.handoff,
    set: (session: DiscoverySession | null) => { value = { ...value, session }; emit(); },
    handoff: (handoff: PendingHandoff | null) => { value = { ...value, handoff }; emit(); },
    consume: (handoff: PendingHandoff) => { if (value.handoff === handoff) { value = { ...value, handoff: null }; emit(); } },
    error: (error: CheckError | null) => { value = { ...value, error }; emit(); },
    notice: (notice: string) => { value = { ...value, notice }; emit(); },
    begin: () => { generation++; value = { ...value, pending: true, error: null, notice: '' }; emit(); return generation; },
    finish: (request: number) => { if (request === generation) { value = { ...value, pending: false }; emit(); } },
    subscribe: (listener: () => void) => { listeners.add(listener); return () => { listeners.delete(listener); }; },
    clear: () => { operation = null; generation++; value = { ...empty }; emit(); },
  };
}
const Context = createContext<ReturnType<typeof makeStore> | null>(null);
export function DiscoverySessionProvider({ children }: { children: ReactNode }) {
  const [store] = useState(makeStore);
  return <Context.Provider value={store}>{children}</Context.Provider>;
}
export function useDiscoverySession() {
  const store = useContext(Context);
  if (!store) throw new Error('Discovery session provider missing');
  return { store, ...useSyncExternalStore(store.subscribe, store.snapshot, () => empty) };
}
