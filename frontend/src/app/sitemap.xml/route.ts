import { backendHeaders } from '../../lib/backend-server';

export const dynamic = 'force-dynamic';
export async function GET() {
  try {
    const url = new URL('/sitemap.xml', process.env.BACKEND_INTERNAL_URL ?? 'http://localhost:8000');
    const response = await fetch(url, { cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(4000), headers: backendHeaders() });
    if (!response.ok) throw new Error('Unavailable');
    return new Response(await response.text(), { headers: { 'Content-Type': 'application/xml; charset=utf-8', 'Cache-Control': 'no-store', 'X-Robots-Tag': 'noindex, nofollow' } });
  } catch { return new Response('Sitemap temporarily unavailable', { status: 503, headers: { 'Cache-Control': 'no-store', 'X-Robots-Tag': 'noindex, nofollow' } }); }
}
