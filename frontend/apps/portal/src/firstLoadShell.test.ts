import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { describe, expect, it } from 'vitest';

import { PORTAL_FIRST_LOAD } from '@supportx/labels/first/portal';

// QA-1223-5: a piece of the shell that shows only on an event (the idle warning after inactivity,
// a lost connection, a licence turning read only, an expired session) is never rendered by a
// screen test, so the first-load run cannot see its labels. This reads the shell's components
// instead: every label key they name must be in a namespace the portal's first load carries.

const UI = join(process.cwd(), '..', '..', 'packages', 'ui', 'src');
const RESOURCES = join(process.cwd(), '..', '..', 'packages', 'labels', 'src', 'resources');

/** The shared components the portal shell renders before, or around, any screen. */
const SHELL = [
  'SessionGate.tsx',
  'IdleWatcher.tsx',
  'MfaReminder.tsx',
  'LocaleNotice.tsx',
  'AppearanceControls.tsx',
  'InvitePage.tsx',
  'DevSignInPage.tsx',
  'errors/ConnectivityBanner.tsx',
  'errors/ErrorBoundary.tsx',
  'errors/describe.ts',
  'errors/FormProblem.tsx',
  'errors/ConflictDialog.tsx',
  'licence/LicenceBanners.tsx',
  'licence/WriteButton.tsx',
  'notifications/NotificationBell.tsx',
  'announcements/AnnouncementBanners.tsx',
  'shell/AppHeader.tsx',
  'shell/AppShell.tsx',
  'shell/AboutDialog.tsx',
  'shell/headerRole.ts',
];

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
  it('every key a shell component names, literal or by prefix, is in a first-load namespace', () => {
    const owner = namespaceOfKey();
    const first = new Set<string>(PORTAL_FIRST_LOAD);
    const astray: string[] = [];
    for (const file of SHELL) {
      const code = readFileSync(join(UI, file), 'utf8');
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
