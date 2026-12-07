import { NextRequest, NextResponse } from 'next/server';
import { localeFromPath } from './lib/i18n';

export function proxy(request: NextRequest) {
  const requestHeaders = new Headers(request.headers);
  requestHeaders.set('x-anspruchradar-locale', localeFromPath(request.nextUrl.pathname));
  const response = NextResponse.next({ request: { headers: requestHeaders } });
  const enabled = process.env.PUBLIC_MODE === '1' && process.env.PUBLIC_INDEXING_ENABLED === '1';
  const path = request.nextUrl.pathname;
  const publicCandidate = /^\/(de|en)\/$/.test(path)
    || /^\/(de\/faelle|en\/cases|de\/unternehmen|en\/companies)\/[a-z0-9-]+\/$/.test(path);
  // Published-record approval and empty/not-found states remain authoritative
  // in SSR metadata. The closed default must be evaluated at runtime, since
  // the same reviewed image is opened only after acceptance.
  if (!enabled || !publicCandidate || request.nextUrl.search) {
    response.headers.set('X-Robots-Tag', 'noindex, nofollow');
  }
  return response;
}

export const config = {
  matcher: ['/((?!_next/static|_next/image|favicon.ico).*)'],
};
