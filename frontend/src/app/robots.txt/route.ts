import { publicUrl } from '../../lib/catalogue';

export const dynamic = 'force-dynamic';
export function GET() {
  const sitemap = process.env.PUBLIC_INDEXING_ENABLED === '1' ? `Sitemap: ${publicUrl('/sitemap.xml')}\n` : '';
  // Crawlers must be able to read each page's noindex before it is approved.
  return new Response(`User-agent: *\nAllow: /\n${sitemap}`, { headers: { 'Content-Type': 'text/plain; charset=utf-8', 'Cache-Control': 'no-store', 'X-Robots-Tag': 'noindex, nofollow' } });
}
