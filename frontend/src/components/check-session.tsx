"use client";
import { createContext, useContext, useState, useSyncExternalStore, type ReactNode } from 'react';
import type { Answers, CheckResponse, Mode, CheckError } from '../lib/api/checks';
import type { Locale } from '../lib/i18n';

export type Session = {
  caseId: string; version: string; answers: Answers; mode: Mode; response: CheckResponse;
  locale: Locale; editing: string | null; drafts: Record<string, unknown>;
};
function makeStore() {
  let value: { session: Session | null; pending: boolean; error: CheckError | null; notice: string } = { session: null, pending: false, error: null, notice: '' }, generation = 0;
  const listeners = new Set<() => void>();
  let operation: { caseId: string; id: string } | null = null;
  const emit = () => listeners.forEach(listener => listener());
  return {
    get: () => value.session,
    operation: (caseId: string) => { if (operation?.caseId !== caseId) operation = { caseId, id: crypto.randomUUID() }; return operation.id; },
    snapshot: () => value,
    set: (next: Session | null) => { if (!next) operation = null; value = { ...value, session: next, pending: next ? value.pending : false }; emit(); },
    error: (error: CheckError | null) => { value = { ...value, error }; emit(); },
    notice: (notice: string) => { value = { ...value, notice }; emit(); },
    subscribe: (listener: () => void) => { listeners.add(listener); return () => { listeners.delete(listener); }; },
    begin: () => { generation++; value = { ...value, pending: true, error: null, notice: '' }; emit(); return generation; },
    finish: (request: number) => { if (request === generation) { value = { ...value, pending: false }; emit(); } },
    generation: () => generation,
  };
}
const Context = createContext<ReturnType<typeof makeStore> | null>(null);
const emptySnapshot = { session: null, pending: false, error: null, notice: '' };
export function CheckSessionProvider({ children }: { children: ReactNode }) {
  const [store] = useState(makeStore);
  return <Context.Provider value={store}>{children}</Context.Provider>;
}
export function useCheckSession() {
  const store = useContext(Context);
  if (!store) throw new Error('Check session provider missing');
  const snapshot = useSyncExternalStore(store.subscribe, store.snapshot, () => emptySnapshot);
  return { store, ...snapshot };
}
