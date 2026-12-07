import type { components } from './schema';
import type { Locale } from '../i18n';

export type CheckResponse = components['schemas']['CheckResponse'];
export type Question = components['schemas']['Question'];
export type CheckResult = components['schemas']['CheckResult'];
export type Answers = Record<string, unknown>;
export type Mode = 'check' | 'estimate';
export class CheckError extends Error {
  constructor(public status: number, public code: string, public fields: Record<string, string> = {}) { super(code); }
}
export async function requestCheck(caseId: string, locale: Locale, signal: AbortSignal, input?: {
  definition_version: string; mode: Mode; answers: Answers; csrf_token: string;
}): Promise<CheckResponse> {
  const body = input ? { definition_version: input.definition_version, mode: input.mode, answers: input.answers } : undefined;
  const response = await fetch(`/api/v1/cases/${caseId}/check/?locale=${locale}`, {
    method: input ? 'POST' : 'GET', credentials: 'same-origin', cache: 'no-store', redirect: 'error', signal,
    headers: input ? { 'Content-Type': 'application/json', 'X-CSRFToken': input.csrf_token } : {},
    ...(input ? { body: JSON.stringify(body) } : {}),
  });
  let data;
  try { data = await response.json(); } catch { throw new CheckError(503, 'SERVICE_UNAVAILABLE'); }
  if (!response.ok) throw new CheckError(response.status, data.code ?? 'SERVICE_UNAVAILABLE', data.field_errors ?? {});
  return data as CheckResponse;
}
