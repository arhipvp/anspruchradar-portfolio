import { describe, expect, it, vi } from 'vitest';
import { createMeasurementStore, emptyMeasurement, MeasurementError, type MeasurementConsent, type Scenario } from '../src/lib/measurement';

const id = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`;
function harness(allowed = false) {
  let sequence = 100, current: MeasurementConsent = { ...emptyMeasurement(true), allowed, grant: allowed ? id(1) : null, revision: allowed ? 1 : 0 };
  const remote = {
    read: vi.fn(async () => ({ ...current })),
    choose: vi.fn(async (_: MeasurementConsent, yes: boolean) => {
      current = { ...current, allowed: yes, grant: yes ? id(sequence++) : null, revision: current.revision + 1, withdrawal_pending: false }; return { ...current };
    }),
    send: vi.fn(async (value: unknown) => { void value; }),
  };
  const deny = vi.fn();
  const store = createMeasurementStore(current, true, { transport: remote, deny, uuid: () => id(sequence++) });
  return { store, remote, deny, server: (value: Partial<MeasurementConsent>) => { current = { ...current, ...value }; } };
}
function finish(h: ReturnType<typeof harness>, flow: string) {
  h.store.phase(flow, 'action_start', 'de'); h.store.phase(flow, 'result_success', 'de');
}
describe('optional measurement operation boundaries', () => {
  it.each<Scenario>(['case-check', 'case-discovery'])('does not measure an existing %s operation after mid-flow permission', async scenario => {
    const h = harness(); h.store.open(id(10), scenario, 'de');
    await h.store.choose(true, 'de', true); finish(h, id(10)); await h.store.flush();
    expect(h.remote.send).not.toHaveBeenCalled();
    h.store.open(id(11), scenario, 'en'); finish(h, id(11)); await h.store.flush();
    expect(h.remote.send.mock.calls.map(([event]) => (event as { name: string }).name)).toEqual(['scenario_open', 'action_start', 'result_success']);
  });
  it('does not duplicate phases on renders, language switches, request retries or later result views', async () => {
    const h = harness(true), flow = id(10);
    h.store.open(flow, 'case-check', 'de'); h.store.open(flow, 'case-check', 'en');
    h.store.phase(flow, 'action_start', 'de'); h.store.phase(flow, 'action_start', 'en');
    h.store.phase(flow, 'action_cancel', 'de'); finish(h, flow); finish(h, flow); await h.store.flush();
    expect(h.remote.send).toHaveBeenCalledTimes(4);
  });
  it('does not treat a displayed historic result without new action as wizard success', async () => {
    const h = harness(true), flow = id(10); h.store.open(flow, 'case-check', 'de');
    h.store.phase(flow, 'result_success', 'de'); await h.store.flush();
    expect(h.remote.send).toHaveBeenCalledTimes(1);
    finish(h, flow); await h.store.flush(); expect(h.remote.send).toHaveBeenCalledTimes(3);
  });
  it('stops locally before a failed server withdrawal and reports pending confirmation', async () => {
    const h = harness(true), flow = id(10); h.store.open(flow, 'case-discovery', 'de');
    h.remote.read.mockRejectedValueOnce(new MeasurementError(503));
    const pending = h.store.choose(false, 'de'); expect(h.deny).toHaveBeenCalledWith(true);
    finish(h, flow); await pending; await h.store.flush();
    expect(h.remote.send).not.toHaveBeenCalled();
    expect(h.store.snapshot()).toMatchObject({ allowed: false, withdrawal_pending: true, error: 'SERVICE_UNAVAILABLE' });
  });
  it('uses a new grant after re-consent and never resumes the old flow', async () => {
    const h = harness(true), old = id(10); h.store.open(old, 'case-check', 'de'); await h.store.flush();
    await h.store.choose(false, 'de'); await h.store.choose(true, 'de', true); finish(h, old);
    const grant = h.store.snapshot().grant; expect(grant).not.toBe(id(1));
    h.store.open(id(11), 'case-check', 'de'); finish(h, id(11)); await h.store.flush();
    expect(h.remote.send.mock.calls.slice(1).map(([event]) => (event as { grant: string }).grant)).toEqual([grant, grant, grant]);
  });
  it('ends the operation across authentication even when the same account returns', async () => {
    const h = harness(true), flow = id(10); h.store.open(flow, 'case-check', 'de'); await h.store.flush();
    h.store.invalidate(); await h.store.refresh('de'); finish(h, flow); await h.store.flush();
    expect(h.remote.send).toHaveBeenCalledTimes(1);
  });
  it('requires a new explicit choice after the server account or consent revision changes', async () => {
    for (const changed of [{ context: `account:${id(2)}` }, { revision: 2 }]) {
      const h = harness(); h.server(changed); await h.store.choose(true, 'de', true);
      expect(h.remote.choose).not.toHaveBeenCalled(); expect(h.store.snapshot().error).toMatch(/CHANGED$/);
    }
  });
  it('ignores a late old-subject rejection after a new valid permission arrived', async () => {
    const h = harness(true); let reject!: (error: Error) => void;
    h.remote.send.mockImplementationOnce(() => new Promise((_, fail) => { reject = fail; }));
    h.store.open(id(10), 'case-check', 'de'); await Promise.resolve();
    h.store.invalidate(); h.server({ grant: id(2), revision: 2 }); await h.store.refresh('de');
    reject(new MeasurementError(409)); await h.store.flush(); expect(h.store.snapshot().allowed).toBe(true);
  });
  it('retries transient intake failures with identical event IDs and a strict payload', async () => {
    const h = harness(true); h.remote.send.mockRejectedValueOnce(new MeasurementError(503));
    h.store.open(id(10), 'case-check', 'de'); await h.store.flush();
    expect(h.remote.send).toHaveBeenCalledTimes(2);
    expect(h.remote.send.mock.calls[0]).toEqual(h.remote.send.mock.calls[1]);
    expect(Object.keys(h.remote.send.mock.calls[0][0] as object).sort()).toEqual(['context', 'event_id', 'flow_id', 'grant', 'locale', 'name', 'revision', 'scenario']);
  });
});
