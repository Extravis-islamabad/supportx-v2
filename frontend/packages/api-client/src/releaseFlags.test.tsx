import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, describe, expect, it } from 'vitest';

import { useReleaseFlag, useReleaseFlags } from './releaseFlags';
import { fakeApi } from './testing';

// ADR-058: release flags hide unfinished work; a flag is on only when the server says so.

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

describe('release flags', () => {
  let restore: () => void = () => undefined;
  afterEach(() => {
    restore();
  });

  it("reads the server's flags; on only when it says true", async () => {
    const fake = fakeApi({
      'GET /api/v1/release-flags': { body: { projects: true, msp: false } },
    });
    restore = fake.restore;
    const all = renderHook(() => useReleaseFlags(), { wrapper });
    await waitFor(() => {
      expect(all.result.current.data).toEqual({ projects: true, msp: false });
    });
    const projects = renderHook(() => useReleaseFlag('projects'), { wrapper });
    await waitFor(() => {
      expect(projects.result.current).toBe(true);
    });
  });

  it('an unknown code, or flags not loaded yet, read as off', () => {
    const fake = fakeApi({ 'GET /api/v1/release-flags': { body: { projects: true } } });
    restore = fake.restore;
    // Before the answer arrives: off, so unfinished work never flashes into view.
    const before = renderHook(() => useReleaseFlag('projects'), { wrapper });
    expect(before.result.current).toBe(false);
    const unknown = renderHook(() => useReleaseFlag('not_a_flag'), { wrapper });
    expect(unknown.result.current).toBe(false);
  });
});
