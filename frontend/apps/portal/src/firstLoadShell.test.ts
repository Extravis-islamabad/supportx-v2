import { readdirSync, readFileSync } from 'node:fs';
import { join, relative } from 'node:path';

import { describe, expect, it } from 'vitest';

import { PORTAL_FIRST_LOAD } from '@supportx/labels/first/portal';

import { code as sourceOf, firstBundleFiles } from './test/firstBundle';

// QA-1223-5: a piece of the shell that shows only on an event (the idle warning after inactivity,
// a lost connection, a licence turning read only, an expired session) is never rendered by a
// screen test, so the first-load run cannot see its labels. This reads the source of the first
// bundle instead (everything main.tsx reaches by static imports, derived, never a hand list):
// every label key it names must be in a namespace the portal's first load carries.

const APP = process.cwd();
const FRONTEND = join(APP, '..', '..');
const RESOURCES = join(FRONTEND, 'packages', 'labels', 'src', 'resources');

function namespaceOfKey(): Map<string, string> {
  const owner = new Map<string, string>();
  for (const entry of readdirSync(RESOURCES, { withFileTypes: true })) {
    if (!entry.isDirectory()) continue;
    const text = readFileSync(join(RESOURCES, entry.name, 'en.ts'), 'utf8');
    for (const match of text.matchAll(/^ {2}'([^']+)':/gm)) {
      if (match[1] !== undefined) owner.set(match[1], entry.name);
    }
  }
  return owner;
}

describe("the portal shell's labels are in its first load (QA-1223-5)", () => {
  const files = firstBundleFiles(join(APP, 'src', 'main.tsx'));

  it('the first bundle reaches the shell, and never a route screen loaded on its own', () => {
    const named = files.map((path) => relative(FRONTEND, path));
    for (const piece of [
      'packages/ui/src/IdleWatcher.tsx',
      'packages/ui/src/SessionGate.tsx',
      'packages/ui/src/errors/ConnectivityBanner.tsx',
      'apps/portal/src/PortalLayout.tsx',
    ]) {
      expect(named).toContain(piece);
    }
    expect(named).not.toContain('apps/portal/src/pages/HomePage.tsx'); // lazy: withLabels
  });

  it('every key the first bundle names, literal or by prefix, is in a first-load namespace', () => {
    const owner = namespaceOfKey();
    const first = new Set<string>(PORTAL_FIRST_LOAD);
    const astray: string[] = [];
    for (const path of files) {
      const file = relative(FRONTEND, path);
      const code = sourceOf(path);
      const literals = new Set(
        [...code.matchAll(/['"]([a-z0-9_]+\.[a-z0-9_.-]+)['"]/g)].map((m) => m[1] ?? ''),
      );
      const prefixes = [...code.matchAll(/`([a-z0-9_.-]+)\.\$\{/g)].map((m) => `${m[1] ?? ''}.`);
      for (const [key, namespace] of owner) {
        if (first.has(namespace)) continue;
        if (literals.has(key) || prefixes.some((prefix) => key.startsWith(prefix))) {
          astray.push(`${key} (${namespace}, used by ${file})`);
        }
      }
    }
    expect(astray).toEqual([]);
  });
});
