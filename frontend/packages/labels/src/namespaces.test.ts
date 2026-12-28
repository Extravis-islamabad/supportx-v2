import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  createI18n,
  forgetNamespacesForTests,
  isNamespaceLoaded,
  loadNamespaces,
  loadWantedIn,
  setNamespaceLoadersForTests,
} from './label';
import { NAMESPACE_LOADERS, NAMESPACES } from './namespaces';

// WP-066 S1: label namespaces load per language, into every instance, and a failure is never
// cached; a language switch loads only the namespaces asked for so far.

const KEY = 'erasure_count.nothing_held'; // an sla label
const ARABIC = 'لا يحتفظ بشيء خاص بالشخص';

afterEach(() => {
  setNamespaceLoadersForTests();
  forgetNamespacesForTests();
});

describe('label namespaces (WP-066)', () => {
  it('reaches every instance: one made before the load and one made after', async () => {
    const before = createI18n('ar');
    expect(await loadNamespaces(['sla'], 'ar')).toBe(true);
    const after = createI18n('ar');
    expect(before.t(KEY)).toBe(ARABIC);
    expect(after.t(KEY)).toBe(ARABIC);
    expect(isNamespaceLoaded('sla', 'ar')).toBe(true);
  });

  it('a failed chunk is never cached: false now, loaded on the next try', async () => {
    setNamespaceLoadersForTests({
      ...NAMESPACE_LOADERS,
      sla: { ...NAMESPACE_LOADERS.sla, ar: () => Promise.reject(new Error('offline')) },
    });
    expect(await loadNamespaces(['sla'], 'ar')).toBe(false);
    expect(isNamespaceLoaded('sla', 'ar')).toBe(false);
    setNamespaceLoadersForTests();
    expect(await loadNamespaces(['sla'], 'ar')).toBe(true);
  });

  it('asks once for a namespace requested twice at the same time', async () => {
    const real = NAMESPACE_LOADERS.sla.ur;
    const once = vi.fn(real);
    setNamespaceLoadersForTests({
      ...NAMESPACE_LOADERS,
      sla: { ...NAMESPACE_LOADERS.sla, ur: once },
    });
    await Promise.all([loadNamespaces(['sla'], 'ur'), loadNamespaces(['sla'], 'ur')]);
    expect(once).toHaveBeenCalledTimes(1);
  });

  it('a language switch loads the namespaces asked for so far, and only those', async () => {
    await loadNamespaces(['sla', 'files'], 'en');
    expect(await loadWantedIn('ur')).toBe(true);
    expect(isNamespaceLoaded('sla', 'ur')).toBe(true);
    expect(isNamespaceLoaded('files', 'ur')).toBe(true);
    expect(isNamespaceLoaded('audit', 'ur')).toBe(false); // never asked for
  });
});

// WP-066 S2a: what a first load relies on stays in the namespaces it carries. A key added in
// another module's folder would load only with that module's screens, so the portal would show it
// as words until then: the test names the key and the folder it belongs in instead.
describe('keys the first load relies on live in its namespaces', () => {
  // The test runs from the package folder (vitest's root), as the other file-reading tests do.
  const resources = join(process.cwd(), 'src', 'resources');
  const folders = readdirSync(resources, { withFileTypes: true })
    .filter((entry) => entry.isDirectory())
    .map((entry) => entry.name);
  const keysIn = (folder: string) =>
    [...readFileSync(join(resources, folder, 'en.ts'), 'utf8').matchAll(/^ {2}'([^']+)':/gm)]
      .map((match) => match[1])
      .filter((key): key is string => key !== undefined);
  // Error toasts can name any module's problem code; the shell's notices are on every page.
  const HOME: [RegExp, string][] = [
    [/^errors\./, 'errors'],
    // The invitation and dev sign-in pages render outside the router, before any route loads; the
    // idle warning, the header's role and layout picker, and a feature's name in a refusal show on
    // any page (QA-1223-5: the idle warning appears only after inactivity, so no screen test saw it).
    [
      /^(auth|reauth|role|licence|entitlement_reason|limit|read_only_paused|invite_page|dev_persona|session|nav_layout|user_type|dev_sign_in|feature)\./,
      'shared',
    ],
    // A refused action's reason, in any toast or disabled button (errors/describe.ts).
    [/^action_reason\./, 'work_items'],
    [/^account\.mfa\.(reminder|reminder_close|reminder_short|set_up|set_up_short)$/, 'shared'],
    [/^my_assets\.title$/, 'shared'],
  ];

  it('every label folder is a namespace with its three loaders (a new module adds itself)', () => {
    expect([...folders].sort()).toEqual([...NAMESPACES].sort());
    for (const name of NAMESPACES) {
      expect(Object.keys(NAMESPACE_LOADERS[name]).sort()).toEqual(['ar', 'en', 'ur']);
    }
  });

  it('an error code, or a key the shell shows, is in the namespace every first load carries', () => {
    const astray = folders.flatMap((folder) =>
      keysIn(folder).flatMap((key) => {
        const home = HOME.find(([pattern]) => pattern.test(key))?.[1];
        return home !== undefined && home !== folder
          ? [`${key} (in ${folder}, belongs in ${home})`]
          : [];
      }),
    );
    expect(astray).toEqual([]);
  });
});
