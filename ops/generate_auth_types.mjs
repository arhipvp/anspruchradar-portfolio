import { spawnSync } from 'node:child_process';
import { readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath, pathToFileURL } from 'node:url';
import openapiTS, { astToString } from '../frontend/node_modules/openapi-typescript/dist/index.mjs';

const root = fileURLToPath(new URL('../', import.meta.url));
const source = spawnSync('uv', ['run', '--no-sync', '--project', 'backend', 'python', '-c', "from importlib.metadata import version;from pathlib import Path;import allauth;assert version('django-allauth')=='65.20.1';print(Path(allauth.__file__).parent/'headless/spec/doc/openapi.yaml')"], { cwd: root, encoding: 'utf8' });
if (source.status !== 0) throw new Error('The locked allauth schema is unavailable');
const output = new URL('../frontend/src/lib/api/auth-schema.d.ts', import.meta.url);
const text = '/** Generated from the installed django-allauth 65.20.1 schema. */\n' + astToString(await openapiTS(pathToFileURL(source.stdout.trim())));
if (process.argv.includes('--check')) {
  if (readFileSync(output, 'utf8') !== text) throw new Error('allauth types drifted; run npm run auth:generate');
} else writeFileSync(output, text, 'utf8');
