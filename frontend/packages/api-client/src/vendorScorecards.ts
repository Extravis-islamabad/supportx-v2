import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call } from './client';
import type { components } from './schema';

// Vendor scorecards (WP-065 B8, D-229): the list over one period, sorted by name or a measure,
// and one vendor's three periods with their monthly trend. Spend is money: null with
// `spend_hidden` for readers without purchase_orders.view_costs (D-164). Live through the
// `vendor_scorecards` list channel and each vendor's `vendor_scorecard` channel.
export type VendorScorecard = components['schemas']['VendorScorecardOut'];
export type VendorScorecardRow = components['schemas']['VendorScorecardRowOut'];
export type VendorScorecards = components['schemas']['VendorScorecardsOut'];
export type VendorScorecardPeriod = VendorScorecard['period'];
export type VendorScorecardTone = NonNullable<VendorScorecard['on_time_tone']>;
export type VendorScorecardSort =
  | 'name'
  | 'on_time_pct'
  | 'sla_pct'
  | 'spend'
  | 'incidents_total'
  | '-name'
  | '-on_time_pct'
  | '-sla_pct'
  | '-spend'
  | '-incidents_total';

export interface VendorScorecardsQuery {
  period: VendorScorecardPeriod;
  includeInactive: boolean;
  sort: VendorScorecardSort;
  search?: string;
  limit?: number;
}

export const vendorScorecardKeys = {
  all: ['vendor-scorecards'] as const,
  list: (query: VendorScorecardsQuery) => ['vendor-scorecards', 'list', query] as const,
  vendor: (id: string) => ['vendor-scorecards', 'vendor', id] as const,
};

export function useVendorScorecards(query: VendorScorecardsQuery, enabled = true) {
  return useInfiniteQuery({
    queryKey: vendorScorecardKeys.list(query),
    queryFn: ({ pageParam }) =>
      call(
        api.GET('/api/v1/procurement/vendor-scorecards', {
          params: {
            query: {
              period: query.period,
              include_inactive: query.includeInactive,
              sort: query.sort,
              filter: query.search
                ? JSON.stringify({ field: 'name', op: 'contains', value: query.search })
                : undefined,
              limit: query.limit ?? 50,
              cursor: pageParam ?? undefined,
              include_total: pageParam === null,
            },
          },
        }),
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => (page.has_more ? page.next_cursor : null),
    enabled,
  });
}

/** One vendor's scorecard: every period computed so far, with its trend. */
export function useVendorScorecard(id: string | undefined) {
  return useQuery({
    queryKey: vendorScorecardKeys.vendor(id ?? ''),
    queryFn: () =>
      call(
        api.GET('/api/v1/procurement/vendors/{vendor_id}/scorecard', {
          params: { path: { vendor_id: id ?? '' } },
        }),
      ),
    enabled: id !== undefined,
    retry: false,
  });
}

/** Recompute one vendor's scorecard now (vendors.manage; at most once a minute). */
export function useRefreshVendorScorecard(id: string) {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: () =>
      call(
        api.POST('/api/v1/procurement/vendors/{vendor_id}/scorecard/refresh', {
          params: { path: { vendor_id: id } },
        }),
      ),
    onSuccess: (saved) => {
      queryClient.setQueryData(vendorScorecardKeys.vendor(id), saved);
      void queryClient.invalidateQueries({ queryKey: [...vendorScorecardKeys.all, 'list'] });
    },
  });
}
