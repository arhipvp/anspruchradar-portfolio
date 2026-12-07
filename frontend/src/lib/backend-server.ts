import 'server-only';

export function backendHeaders(extra: Record<string, string> = {}) {
  const origin = new URL(process.env.PUBLIC_ORIGIN ?? 'http://localhost:8080');
  // Node fetch uses the connection host; production explicitly allows the
  // private service name. Canonical URLs still come from PUBLIC_ORIGIN.
  return { 'X-Forwarded-Proto': origin.protocol.slice(0, -1), ...extra };
}
