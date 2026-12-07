import "server-only";
import type { paths } from "./schema";

type Health = paths["/health/ready/"]["get"]["responses"][200]["content"]["application/json"];

export async function backendReady(): Promise<boolean> {
  try {
    const origin = process.env.BACKEND_INTERNAL_URL ?? "http://backend:8000";
    const response = await fetch(new URL("/health/ready/", origin), {
      cache: "no-store", signal: AbortSignal.timeout(4000), redirect: "error"
    });
    if (!response.ok) return false;
    const body: Health = await response.json();
    return body.status === "ok";
  } catch {
    return false;
  }
}
