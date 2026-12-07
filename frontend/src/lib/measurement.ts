import { csrf } from './api/accounts';
import type { components } from './api/schema';
import type { Locale } from './i18n';

export type MeasurementConsent = components['schemas']['ConsentDTO'];
export const NOTICE_VERSION = 'anspruchradar-analytics-2026-10-30-v1';
export type Scenario = 'case-check' | 'case-discovery';
export type Phase = 'scenario_open' | 'action_start' | 'result_success' | 'action_error' | 'action_cancel';
type EventInput = components['schemas']['EventInput'];
export type MeasurementState = MeasurementConsent & { known: boolean; busy: boolean; error: string };
export class MeasurementError extends Error {
  constructor(public status: number, public code = 'SERVICE_UNAVAILABLE') { super(code); }
}
export const emptyMeasurement = (enabled: boolean): MeasurementConsent => ({ notice_version: NOTICE_VERSION, enabled, allowed: false, revision: 0, context: 'browser', grant: null, expires_at: null, withdrawal_pending: false, erasure_pending: false, csrf_token: '' });

function consent(value: unknown): MeasurementConsent {
  const row = value as MeasurementConsent | null;
  if (!row || typeof row.notice_version !== 'string' || typeof row.enabled !== 'boolean' || typeof row.allowed !== 'boolean' || !Number.isInteger(row.revision)
    || row.revision < 0 || typeof row.context !== 'string' || !/^(browser|account:[a-f0-9-]{36})$/.test(row.context)
    || typeof row.csrf_token !== 'string' || typeof row.withdrawal_pending !== 'boolean' || typeof row.erasure_pending !== 'boolean'
    || row.allowed && (typeof row.grant !== 'string' || !/^[a-f0-9-]{36}$/.test(row.grant))) throw new MeasurementError(503);
  return row;
}
async function api(path: string, locale: Locale, method = 'GET', body?: unknown, bootstrap = false) {
  if (method !== 'GET' && !csrf()) await api('consent', locale, 'GET', undefined, true);
  let response: Response;
  try {
    response = await fetch(`/api/v1/analytics/${path}/?locale=${locale}${method === 'GET' && !bootstrap ? '&csrf=0' : ''}`, {
      method, credentials: 'same-origin', cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(4000),
      headers: method === 'GET' ? {} : { 'Content-Type': 'application/json', 'X-CSRFToken': csrf() },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });
  } catch { throw new MeasurementError(503); }
  let value;
  try { value = await response.json(); } catch { throw new MeasurementError(503); }
  if (!response.ok) throw new MeasurementError(response.status, value.code);
  return value;
}
export const readMeasurement = async (locale: Locale) => consent(await api('consent', locale));
const transport = {
  read: readMeasurement,
  choose: async (value: MeasurementConsent, allowed: boolean, locale: Locale, adult: boolean) => consent(await api('consent', locale, 'PUT', { allowed, adult, context: value.context, revision: value.revision, notice_version: NOTICE_VERSION })),
  send: async (value: EventInput, locale: Locale) => { await api('events', locale, 'POST', value); },
};
export function denyMeasurementLocally(denied: boolean) {
  if (typeof document === 'undefined') return;
  document.cookie = `ar_measurement_denied=${denied ? '1' : ''}; Max-Age=${denied ? 90 * 86400 : 0}; Path=/; SameSite=Lax${location.protocol === 'https:' ? '; Secure' : ''}`;
}

type Flow = { epoch: number; permission: MeasurementConsent | null; scenario: Scenario; done: boolean; phases: Set<Phase>; queue: Promise<void> };
export function createMeasurementStore(initial: MeasurementConsent, enabled: boolean, options: { transport?: typeof transport; deny?: typeof denyMeasurementLocally; uuid?: () => string } = {}) {
  const remote = options.transport ?? transport, deny = options.deny ?? denyMeasurementLocally, uuid = options.uuid ?? (() => crypto.randomUUID());
  let state: MeasurementState = { ...initial, known: true, busy: false, error: '' }, epoch = 0, request = 0, broadcast = () => {};
  const listeners = new Set<() => void>(), flows = new Map<string, Flow>();
  const emit = () => listeners.forEach(fn => fn());
  function apply(value: MeasurementConsent) {
    if (state.context !== value.context || state.grant !== value.grant || state.revision !== value.revision || state.enabled !== value.enabled || state.notice_version !== value.notice_version) epoch++;
    state = { ...value, known: true, busy: false, error: '' }; emit();
  }
  function invalidate() { epoch++; request++; state = { ...state, allowed: false, grant: null, known: false, busy: false }; emit(); }
  const live = (flow: Flow) => enabled && state.notice_version === NOTICE_VERSION && flow.epoch === epoch && state.enabled && state.allowed && flow.permission !== null && flow.permission.grant === state.grant && flow.permission.context === state.context;
  function phase(id: string, name: Phase, locale: Locale) {
    const flow = flows.get(id);
    if (!flow || !live(flow) || flow.done || flow.phases.has(name) || name === 'result_success' && !flow.phases.has('action_start')) return;
    flow.phases.add(name);
    if (name === 'result_success') flow.done = true;
    const permission = flow.permission!;
    const event: EventInput = { event_id: uuid(), flow_id: id, name, scenario: flow.scenario, locale, grant: permission.grant!, revision: permission.revision, context: permission.context };
    flow.queue = flow.queue.then(async () => {
      if (!live(flow)) return;
      for (let attempt = 0; attempt < 2 && live(flow); attempt++) {
        try { await remote.send(event, locale); return; }
        catch (error) {
          if (!live(flow)) return;
          if (error instanceof MeasurementError && [401, 403, 409].includes(error.status)) { invalidate(); return; }
          if (!(error instanceof MeasurementError) || error.status < 500 && error.status !== 429) return;
          if (attempt === 0) await new Promise(resolve => setTimeout(resolve, 200));
        }
      }
    });
  }
  async function refresh(locale: Locale, announce = false) {
    if (!enabled) return;
    const sequence = ++request;
    try { const value = await remote.read(locale); if (request === sequence) apply(value); }
    catch { if (request === sequence) { invalidate(); state = { ...state, busy: false, error: announce ? 'SERVICE_UNAVAILABLE' : '' }; emit(); } }
  }
  return {
    snapshot: () => state, subscribe: (fn: () => void) => { listeners.add(fn); return () => { listeners.delete(fn); }; },
    invalidate, refresh, notifier: (fn: () => void) => { broadcast = fn; },
    open: (id: string, scenario: Scenario, locale: Locale) => {
      if (flows.has(id)) return;
      if (flows.size >= 128) flows.delete(flows.keys().next().value!);
      flows.set(id, { epoch, permission: state.known && state.enabled && state.allowed ? { ...state } : null, scenario, done: false, phases: new Set(), queue: Promise.resolve() });
      phase(id, 'scenario_open', locale);
    },
    phase, cancel: (id: string, locale: Locale) => { phase(id, 'action_cancel', locale); const flow = flows.get(id); if (flow) flow.done = true; },
    flush: async () => { await Promise.all([...flows.values()].map(flow => flow.queue)); },
    choose: async (allowed: boolean, locale: Locale, adult = false) => {
      if (!enabled || state.busy || allowed && (!state.known || !adult)) return;
      const expected = { context: state.context, revision: state.revision }, sequence = ++request;
      if (!allowed) { deny(true); epoch++; state = { ...state, allowed: false, grant: null, withdrawal_pending: true }; broadcast(); }
      state = { ...state, busy: true, error: '' }; emit();
      try {
        const fresh = await remote.read(locale);
        if (sequence !== request) return;
        if (allowed && fresh.notice_version !== NOTICE_VERSION) { apply(fresh); state = { ...state, error: 'NOTICE_CHANGED' }; emit(); return; }
        if (fresh.context !== expected.context || fresh.revision !== expected.revision) { apply(fresh); state = { ...state, error: fresh.context !== expected.context ? 'ACCOUNT_CHANGED' : 'CONSENT_CHANGED' }; emit(); return; }
        const value = await remote.choose(fresh, allowed, locale, adult);
        if (sequence !== request) return;
        if (allowed) deny(false);
        apply(value); broadcast();
      } catch (error) {
        if (sequence === request) { state = { ...state, busy: false, error: error instanceof MeasurementError ? error.code : 'SERVICE_UNAVAILABLE' }; emit(); }
      }
    },
  };
}
