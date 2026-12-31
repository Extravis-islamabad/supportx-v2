import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  createI18n,
  forgetNamespacesForTests,
  isNamespaceLoaded,
  loadNamespaces,
  loadWantedIn,
  setNamespaceLoadersForTests,
} from './label';
import { NAMESPACE_LOADERS } from './namespaces';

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
