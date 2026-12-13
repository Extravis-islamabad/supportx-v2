import { afterEach, describe, expect, it, vi } from 'vitest';

import { isApplePlatform } from './platform';

// QA 12-12: the search box said "Ctrl K" on a Mac; Apple devices show "⌘ K".
describe('isApplePlatform', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('is true on a Mac by the user agent, false on Windows', () => {
    vi.stubGlobal('navigator', { userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 15_2)' });
    expect(isApplePlatform()).toBe(true);
    vi.stubGlobal('navigator', { userAgent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)' });
    expect(isApplePlatform()).toBe(false);
  });

  it('prefers client hints where the browser gives them', () => {
    vi.stubGlobal('navigator', {
      userAgent: 'Mozilla/5.0 (X11; Linux x86_64)',
      userAgentData: { platform: 'macOS' },
    });
    expect(isApplePlatform()).toBe(true);
  });
});
