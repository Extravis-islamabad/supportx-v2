import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { renderHook, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, describe, expect, it } from 'vitest';

import { HEALTH_BATCH, useCiHealth } from './monitoring';
import { fakeApi } from './testing';

// REQ-CMDB-012: CI health from MonetX read in batches the server accepts (≤ 200 IDs), silently.

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const id = (n: number) => `a0000000-0000-7000-8000-${String(n).padStart(12, '0')}`;

describe('useCiHealth', () => {
  let restore: () => void = () => undefined;
  afterEach(() => {
    restore();
  });

  it('asks in batches of at most 200 distinct IDs and joins the answers', async () => {
    const fake = fakeApi({
      'GET /api/v1/monitoring/health': (c) => ({
        body: {
          items: c.url.searchParams.getAll('ci_ids').map((ci) => ({
            ci_id: ci,
            state: 'up',
            since: null,
            problem_count: 0,
            reason: null,
          })),
        },
      }),
    });
    restore = fake.restore;
    const ids = Array.from({ length: 250 }, (_, i) => id(i));
    const { result } = renderHook(() => useCiHealth([...ids, id(0)]), { wrapper });
    await waitFor(() => {
      expect(result.current.byId.size).toBe(250);
    });
    const calls = fake.find('GET', '/api/v1/monitoring/health');
    const sizes = calls.map((c) => c.url.searchParams.getAll('ci_ids').length);
    expect(sizes.sort((a, b) => a - b)).toEqual([50, HEALTH_BATCH, HEALTH_BATCH]);
    expect(result.current.unavailable).toBe(false);
    expect(result.current.pending).toBe(false);
  });

  it('asks nothing for no IDs, or when disabled', async () => {
    const fake = fakeApi({ 'GET /api/v1/monitoring/health': { body: { items: [] } } });
    restore = fake.restore;
    renderHook(() => useCiHealth([]), { wrapper });
    renderHook(() => useCiHealth([id(1)], false), { wrapper });
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(fake.find('GET', '/api/v1/monitoring/health')).toEqual([]);
  });

  it('AC2: a failed read, or a CI MonetX could not be read for, is unavailable', async () => {
    const fake = fakeApi({ 'GET /api/v1/monitoring/health': { status: 503, body: {} } });
    restore = fake.restore;
    const failed = renderHook(() => useCiHealth([id(1)]), { wrapper });
    await waitFor(() => {
      expect(failed.result.current.unavailable).toBe(true);
    });
    fake.restore();
    const unreachable = fakeApi({
      'GET /api/v1/monitoring/health': {
        body: {
          items: [
            {
              ci_id: id(2),
              state: 'unknown',
              since: null,
              problem_count: 0,
              reason: 'monitoring_unreachable',
            },
          ],
        },
      },
    });
    restore = unreachable.restore;
    const breaker = renderHook(() => useCiHealth([id(2)]), { wrapper });
    await waitFor(() => {
      expect(breaker.result.current.unavailable).toBe(true);
    });
  });
});
