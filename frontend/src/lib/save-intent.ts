import type { SaveInput } from './api/accounts';

export type SavedSource = { id: string; version: number; definition_version: string; status: 'draft' | 'completed' };
export type SaveIntent = { input: SaveInput; requestId: string; expires: number; owner: string | null; source: SavedSource | null };
const uuid = /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/;
function object(value: unknown): value is Record<string, unknown> { return Boolean(value) && typeof value === 'object' && !Array.isArray(value); }
export function parseSaveIntent(raw: string, now = Date.now()): SaveIntent {
  const value: unknown = JSON.parse(raw);
  if (raw.length > 40000 || !object(value) || Object.keys(value).some(key => !['input', 'requestId', 'expires', 'owner', 'source'].includes(key))) throw new Error('Invalid handoff');
  const input = value.input;
  if (!object(input) || Object.keys(input).some(key => !['flow', 'case_id', 'definition_version', 'mode', 'answers'].includes(key)) || !['case', 'discovery'].includes(String(input.flow)) || !['check', 'estimate'].includes(String(input.mode)) || !object(input.answers) || Object.keys(input.answers).length > 50 || typeof input.definition_version !== 'string' || !/^(?:[a-f0-9]{64}|[a-f0-9-]{36})$/.test(input.definition_version)) throw new Error('Invalid handoff');
  if (input.flow === 'case' ? typeof input.case_id !== 'string' || !uuid.test(input.case_id) : input.case_id != null || input.mode !== 'check') throw new Error('Invalid handoff');
  for (const [id, answer] of Object.entries(input.answers)) {
    if (!/^[a-z][a-z0-9_]{0,47}$/.test(id) || !(answer === null || typeof answer === 'boolean' || typeof answer === 'string' || typeof answer === 'number' && Number.isSafeInteger(answer) || Array.isArray(answer) && answer.every(item => typeof item === 'string'))) throw new Error('Invalid handoff');
  }
  if (typeof value.requestId !== 'string' || !uuid.test(value.requestId) || typeof value.expires !== 'number' || value.expires <= now || value.expires > now + 86400000 || !(value.owner === null || typeof value.owner === 'string' && uuid.test(value.owner))) throw new Error('Expired handoff');
  if (value.source !== null && (!object(value.source) || Object.keys(value.source).some(key => !['id', 'version', 'definition_version', 'status'].includes(key)) || typeof value.source.id !== 'string' || !uuid.test(value.source.id) || typeof value.source.version !== 'number' || !Number.isSafeInteger(value.source.version) || value.source.version < 1 || !['draft', 'completed'].includes(String(value.source.status)) || value.source.definition_version !== input.definition_version)) throw new Error('Invalid source');
  return value as unknown as SaveIntent;
}
