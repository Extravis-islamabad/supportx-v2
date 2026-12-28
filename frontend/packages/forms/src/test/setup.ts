// WP-066: tests render with every English label, as before (the apps register their own sets).
import '@supportx/labels/full';
import { cleanup } from '@testing-library/react';
import { afterEach } from 'vitest';
import { loadAllLocales } from '@supportx/labels';

afterEach(() => {
  cleanup();
});

// jsdom has no matchMedia; Ant Design's responsive utilities need it. Left untyped on purpose:
// the legacy addListener/removeListener pair is still called by some Ant Design internals.
Object.defineProperty(window, 'matchMedia', {
  writable: true,
  value: (query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: () => undefined,
    removeListener: () => undefined,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    dispatchEvent: () => false,
  }),
});

// jsdom has no clipboard; "Copy reference" writes to it.
Object.defineProperty(navigator, 'clipboard', {
  configurable: true,
  value: { writeText: () => Promise.resolve() },
});

// Arabic and Urdu load on demand in the app (REQ-PRT-023); tests render any language at once.
await loadAllLocales();
