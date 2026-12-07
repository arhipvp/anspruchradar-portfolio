import { afterEach, describe, expect, it } from 'vitest';
import { alternates, formatDate, publicUrl } from '../src/lib/catalogue';

const previous = process.env.PUBLIC_ORIGIN;
afterEach(() => { if (previous === undefined) delete process.env.PUBLIC_ORIGIN; else process.env.PUBLIC_ORIGIN = previous; });
describe('catalogue addresses and dates', () => {
  it('uses the configured origin and clean equivalent paths', () => {
    process.env.PUBLIC_ORIGIN = 'https://example.test';
    expect(alternates('en', { de: '/de/faelle/test/', en: '/en/cases/test/' })).toEqual({
      canonical: 'https://example.test/en/cases/test/', languages: {
        de: 'https://example.test/de/faelle/test/', en: 'https://example.test/en/cases/test/',
      },
    });
  });
  it('rejects credentials and non-origin configuration', () => {
    for (const origin of ['https://user:password@example.test', 'https://example.test/path', 'https://example.test?token=x', 'file:///']) {
      process.env.PUBLIC_ORIGIN = origin;
      expect(() => publicUrl('/de/')).toThrow();
    }
  });
  it('keeps a date-only value on its calendar day in every time zone', () => {
    expect(formatDate('2026-10-27', 'en', 'America/Los_Angeles')).toBe('27 Oct 2026');
    expect(formatDate('2026-10-27T23:30:00Z', 'en', 'Europe/Berlin', true)).toContain('28 Oct 2026');
    expect(formatDate('2026-10-27T23:30:00Z', 'en', 'America/Los_Angeles', true)).toContain('27 Oct 2026');
  });
});
