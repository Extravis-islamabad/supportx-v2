// Licence compliance and downgrade rights (WP-065 L5; REQ-SAM-014, -015) under /api/v1/software.
// Compliance is computed live by the server (one query per screen); it sits under the software
// root, so every software event (installations, allocations, licences) refetches it.
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call } from './client';
import type { components } from './schema';
import { softwareKeys } from './software';

export type ComplianceStatus = components['schemas']['ComplianceOut']['status'];
export type TitleCompliance = components['schemas']['TitleComplianceOut'];
export type LicenceRights = components['schemas']['LicenceRightsOut'];

export interface ComplianceQuery {
  siteId?: string;
  status?: ComplianceStatus;
}

export const complianceKeys = {
  overview: (q: ComplianceQuery) => [...softwareKeys.all, 'compliance', q] as const,
  rights: (licenceId: string) => [...softwareKeys.all, 'licences', 'rights', licenceId] as const,
};

/** Every managed title's standing, alphabetical, a page at a time. */
export function useSoftwareCompliance(query: ComplianceQuery) {
  return useInfiniteQuery({
    queryKey: complianceKeys.overview(query),
    queryFn: ({ pageParam }) =>
      call(
        api.GET('/api/v1/software/compliance', {
          params: {
            query: { site_id: query.siteId, status: query.status, after: pageParam ?? undefined },
          },
        }),
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.after,
  });
}

/** The titles a licence may also cover, and the seats it gave them. */
export function useLicenceRights(licenceId: string | undefined) {
  return useQuery({
    queryKey: complianceKeys.rights(licenceId ?? ''),
    queryFn: () =>
      call(
        api.GET('/api/v1/software/licences/{licence_id}/rights', {
          params: { path: { licence_id: licenceId ?? '' } },
        }),
      ),
    enabled: licenceId !== undefined && licenceId !== '',
  });
}

/** Replaces a licence's downgrade rights (If-Match on the licence's version). */
export function useSetLicenceRights() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: (change: { licenceId: string; version: number; titleIds: string[] }) =>
      call(
        api.PUT('/api/v1/software/licences/{licence_id}/rights', {
          params: {
            header: { 'If-Match': `"${String(change.version)}"` },
            path: { licence_id: change.licenceId },
          },
          body: { title_ids: change.titleIds },
        }),
      ),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: softwareKeys.all }),
  });
}
