import type { components } from './schema';
import type { Locale } from '../i18n';
import { CheckError, type Answers } from './checks';

type Schema = components['schemas'];
export type DiscoveryResponse = Schema['DiscoveryResponse'];
export type DiscoveryQuestion = Schema['DiscoveryQuestion'];
export type DiscoveryOption = Schema['DiscoveryOption'];
export type Candidate = Schema['DiscoveryCandidate'];
export type Handoff = Schema['DiscoveryHandoffResponse'];
export type OptionsResponse = Schema['DiscoveryOptionsResponse'];
export async function requestDiscovery<T>(locale: Locale, signal: AbortSignal, input?: {
  definition_version: string; answers: Answers; csrf_token: string;
  limit?: number; cursor?: string | null; question_id?: string; q?: string;
  case_id?: string; case_definition_version?: string;
}, endpoint: '' | 'options/' | 'handoff/' = ''): Promise<T> {
  const body = input ? Object.fromEntries(Object.entries(input).filter(([key]) => key !== 'csrf_token')) : undefined;
  const response = await fetch(`/api/v1/discovery/${endpoint}?locale=${locale}`, {
    method: input ? 'POST' : 'GET', credentials: 'same-origin', cache: 'no-store', redirect: 'error', signal,
    headers: input ? { 'Content-Type': 'application/json', 'X-CSRFToken': input.csrf_token } : {},
    ...(body ? { body: JSON.stringify(body) } : {}),
  });
  let data;
  try { data = await response.json(); } catch { throw new CheckError(503, 'SERVICE_UNAVAILABLE'); }
  if (!response.ok) throw new CheckError(response.status, data.code ?? 'SERVICE_UNAVAILABLE', data.field_errors ?? {});
  return data as T;
}
