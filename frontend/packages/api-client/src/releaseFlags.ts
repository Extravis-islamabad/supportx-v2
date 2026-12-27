import { useQuery } from '@tanstack/react-query';

import { api, call } from './client';
import { queryKeys } from './keys';

/** `{code: on}` for every registered release flag (ADR-058). */
export type ReleaseFlags = Record<string, boolean>;

/**
 * GET /release-flags: which unfinished work is shown yet (ADR-058, architecture.md §16.1).
 * Never licensing: what a customer may use is `useEntitlements`. Flags come from the server's
 * settings and change only with a restart, so they're read once per session and again on
 * reconnect; there is no realtime channel for them.
 */
export function useReleaseFlags(enabled = true) {
  return useQuery({
    queryKey: queryKeys.releaseFlags,
    queryFn: (): Promise<ReleaseFlags> => call(api.GET('/api/v1/release-flags')),
    enabled,
    staleTime: Number.POSITIVE_INFINITY,
    refetchOnReconnect: true,
  });
}

/**
 * One flag: `true` only when the server says so. A code it doesn't know, or flags not loaded
 * yet, read as off, so unfinished work never flashes into view.
 */
export function useReleaseFlag(code: string): boolean {
  return useReleaseFlags().data?.[code] === true;
}
