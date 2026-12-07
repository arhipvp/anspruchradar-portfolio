import "server-only";
import { cache } from "react";
import type { components } from "./schema";
import type { Locale } from "../i18n";
import { backendHeaders } from '../backend-server';

type Schema = components["schemas"];
export type Company = Schema["Company"];
export type CasePreview = Schema["CasePreview"];
export type CaseDetail = Schema["CaseDetail"];
export type Action = Schema["Action"];
export type Paths = Record<Locale, string>;
export class ApiError extends Error {
  constructor(public status: number) { super(`Catalogue unavailable (${status})`); }
}

async function read<T>(path: string, locale: Locale, query: Record<string, string> = {}): Promise<T> {
  const url = new URL(`/api/v1/${path}`, process.env.BACKEND_INTERNAL_URL ?? "http://localhost:8000");
  url.search = new URLSearchParams({ locale, ...query }).toString();
  let response: Response;
  try {
    response = await fetch(url, { cache: "no-store", signal: AbortSignal.timeout(4000), redirect: "error", headers: backendHeaders() });
  } catch { throw new ApiError(503); }
  if (!response.ok) throw new ApiError([400, 404].includes(response.status) ? response.status : 503);
  try { return await response.json() as T; } catch { throw new ApiError(503); }
}

export const getCompany = cache((locale: Locale, slug: string) =>
  read<Company>(`companies/by-slug/${encodeURIComponent(slug)}/`, locale));
export const getCase = cache((locale: Locale, slug: string, cursor = "") =>
  read<CaseDetail>(`cases/by-slug/${encodeURIComponent(slug)}/`, locale, cursor ? { cursor } : {}));
export const listCompanies = (locale: Locale, query: Record<string, string>) =>
  read<Schema["CompanyPage"]>("companies/", locale, query);
export const listCases = (locale: Locale, query: Record<string, string> = {}) =>
  read<Schema["CasePage"]>("cases/", locale, query);
