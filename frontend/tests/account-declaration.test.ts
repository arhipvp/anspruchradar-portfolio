import { readFileSync } from 'node:fs';
import { expect, test } from 'vitest';
import { ACCOUNT_DECLARATION_VERSION } from '../src/lib/api/accounts';
import legal from '../src/content/legal.json';

test('registration declares the same terms version as both legal pages and backend', () => {
  expect(legal.de.terms.intro).toContain(ACCOUNT_DECLARATION_VERSION);
  expect(legal.en.terms.intro).toContain(ACCOUNT_DECLARATION_VERSION);
  const backend = readFileSync(new URL('../../backend/config/settings/base.py', import.meta.url), 'utf8');
  expect(backend).toContain(`ACCOUNT_DECLARATION_VERSION = "${ACCOUNT_DECLARATION_VERSION}"`);
});
