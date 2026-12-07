import { describe, expect, it } from 'vitest';
import { accountPath, radarPath, safeReturn } from '../src/lib/i18n/accounts';
import { parseSaveIntent } from '../src/lib/save-intent';

const id = '00000000-0000-4000-8000-000000000001', now = 100000000;
const intent = { input: { flow: 'case', case_id: id, definition_version: id, mode: 'check', answers: { contract: null, count: 0, choices: [] } }, requestId: id, expires: now + 86400000, owner: null, source: null };
describe('private save handoff', () => {
  it('preserves explicit unknown, empty and zero without a result or token', () => {
    expect(parseSaveIntent(JSON.stringify(intent), now)).toEqual(intent);
  });
  it('rejects expired, future, malformed and oversized state', () => {
    for (const changed of [{ ...intent, expires: now }, { ...intent, expires: now + 86400001 }, { ...intent, owner: 'foreign' }, { ...intent, requestId: 'bad' }, { ...intent, input: { ...intent.input, answers: [] } }, { ...intent, input: { ...intent.input, answers: { value: { password: 'never' } } } }]) expect(() => parseSaveIntent(JSON.stringify(changed), now)).toThrow();
    expect(() => parseSaveIntent('not-json', now)).toThrow();
    expect(() => parseSaveIntent(JSON.stringify({ ...intent, input: { ...intent.input, answers: { value: 'x'.repeat(40001) } } }), now)).toThrow();
  });
  it('does not restore server outcomes or credential fields from storage', () => {
    for (const field of ['password', 'token', 'result', 'outcome', 'estimate']) expect(() => parseSaveIntent(JSON.stringify({ ...intent, input: { ...intent.input, [field]: 'private' } }), now)).toThrow();
  });
});
describe('account routes and redirects', () => {
  it('rejects external, encoded and protocol-relative return addresses', () => {
    for (const path of ['https://foreign.test/', '//foreign.test/', '/%2f%2fforeign.test', '/\\foreign.test', 'javascript:alert(1)']) expect(safeReturn(path, 'de')).toBe('/de/radar/');
    expect(safeReturn('/en/radar/checks/?answers=private', 'en')).toBe('/en/radar/checks/');
  });
  it('has equivalent DE/EN account and private routes', () => {
    expect(accountPath('de', 'verify')).toBe('/de/konto/bestaetigen/');
    expect(accountPath('en', 'reset')).toBe('/en/account/reset-password/');
    expect(radarPath('de', 'checks', id)).toBe(`/de/radar/pruefungen/${id}/`);
  });
});
