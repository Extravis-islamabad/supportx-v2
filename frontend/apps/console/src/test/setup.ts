import { cleanup, configure } from '@testing-library/react';
import { afterEach, vi } from 'vitest';

import { inertClientFactory, setDefaultClientFactory } from '@supportx/realtime';
import { loadAllLocales } from '@supportx/labels';

// The rich-text editor (@tiptap/react) destroys itself on a 1 ms timer after unmount. Let that
// timer run here, while jsdom's window still exists: otherwise it can fire after the test file's
// environment is torn down ("window is not defined", an unhandled error that fails the whole
// run although every test passed; it dropped #249 from the merge queue). A test that left fake
// timers on has its pending ones run first and gets real timers back (lane A), so the flake
// cannot return through it.
async function settleEditors(): Promise<void> {
  if (vi.isFakeTimers()) {
    vi.runOnlyPendingTimers();
    vi.useRealTimers();
  }
  await new Promise((resolve) => setTimeout(resolve, 5));
}

afterEach(async () => {
  cleanup();
  await settleEditors();
  // Forms keep what was typed in session storage (useKeptDraft): never into the next test.
  window.sessionStorage.clear();
});

// Pages are lazy routes: the first test of a file also waits for the page module to be
// transformed, which takes over the default 1 s `findBy` budget on a cold CI runner.
configure({ asyncUtilTimeout: 5000 });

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

// jsdom has no ResizeObserver; React Flow (the workflow designer and the record's workflow
// diagram) watches its pane's size, which never changes in jsdom.
if (!('ResizeObserver' in window)) {
  class NoResize {
    observe = () => undefined;
    unobserve = () => undefined;
    disconnect = () => undefined;
  }
  Object.assign(window, { ResizeObserver: NoResize });
}

// jsdom has no DOMMatrixReadOnly either; React Flow reads the canvas zoom from it when a step
// is measured again (its outputs arrived, QA P4-09). Nothing is ever zoomed in jsdom: scale 1.
if (!('DOMMatrixReadOnly' in window)) {
  class FlatMatrix {
    readonly m22 = 1;
  }
  Object.assign(window, { DOMMatrixReadOnly: FlatMatrix });
}

// No realtime gateway in unit tests: the realtime package has its own tests with a fake client.
setDefaultClientFactory(inertClientFactory);

// jsdom has no layout: the rich-text editor (ProseMirror) measures the caret when it scrolls to
// an insertion (templates, typed text). Empty rectangles are enough for tests.
const noRects = () => ({ length: 0, item: () => null, [Symbol.iterator]: [][Symbol.iterator] });
for (const proto of [Range.prototype, Element.prototype, Text.prototype] as object[]) {
  Object.assign(proto, {
    getClientRects: noRects,
    getBoundingClientRect: () => new DOMRect(0, 0, 0, 0),
  });
}

// jsdom has no scrolling: a page that scrolls a field into view (a refused save naming it,
// QA10-P3-08) threw "scrollIntoView is not a function" as an unhandled error, failing every
// frontend run on main although the tests passed. A no-op is enough in tests.
if (typeof Element.prototype.scrollIntoView !== 'function') {
  Element.prototype.scrollIntoView = () => undefined;
}

// A UI language remembered by one test's session never starts the next test's app (V-01).
afterEach(() => {
  window.localStorage.removeItem('supportx.locale');
});

// Arabic and Urdu load on demand in the app (REQ-PRT-023); tests render any language at once.
// WP-066: tests render with every English label, as the console does. With SX_LABELS=first
// (S2b, off by default until the console's screens load their own) they start from only the
// console's first-load set, and a label outside it fails the test that showed it.
const FIRST_LOAD = process.env.SX_LABELS === 'first';
if (FIRST_LOAD) await import('@supportx/labels/first/console');
else await import('@supportx/labels/full');

await loadAllLocales();

// P9 (rule d): a label missing from every file shows a fallback on screen, so it fails the test
// that rendered it (the WP-066 triage found 22 such keys, most in fixtures that used codes the
// server never sends). A test that spies on console.warn itself takes the warning instead.
// In the first-load mode the same warning means a label outside the first-load set.
const missingEverywhere: string[] = [];
const warnAsBefore = console.warn.bind(console);
console.warn = (...args: unknown[]) => {
  const found = /\[labels\] missing label for "([^"]+)"/.exec(String(args[0]));
  if (found?.[1] !== undefined) missingEverywhere.push(found[1]);
  warnAsBefore(...args);
};
afterEach(() => {
  const keys = [...new Set(missingEverywhere.splice(0))];
  // Unmounted first: a throw here must not leave this test's screen for the next one.
  if (keys.length > 0) cleanup();
  if (keys.length > 0) {
    const where = FIRST_LOAD ? "the console's first load" : 'every file';
    throw new Error(`labels missing from ${where}: ${JSON.stringify(keys)}`);
  }
});
