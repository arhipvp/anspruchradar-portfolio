import { afterEach, expect, it, vi } from 'vitest';

vi.mock('server-only', () => ({}));
const wireCookie = 'ar_analytics=00000000-0000-4000-8000-000000000001:timestamp:synthetic-signature; csrftoken=synthetic';
vi.mock('next/headers', () => ({ headers: async () => new Headers({ cookie: wireCookie }) }));

afterEach(() => vi.unstubAllGlobals());

it('preserves signed Django cookie bytes across SSR forwarding', async () => {
  const fetch = vi.fn().mockResolvedValue(new Response('{}', { status: 200 }));
  vi.stubGlobal('fetch', fetch);
  const { accountRead } = await import('../src/lib/account-server');
  await accountRead('analytics/consent/?csrf=0', 'en');
  const [, options] = fetch.mock.calls[0];
  expect(options.headers.Cookie).toBe(wireCookie);
  expect(options.headers.Cookie).not.toContain('%3A');
});
