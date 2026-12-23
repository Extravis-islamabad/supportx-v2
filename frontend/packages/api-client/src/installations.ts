// Software installations and licence allocation (WP-065 L4; REQ-SAM-005, -013) under
// /api/v1/software. Creates carry the form's Idempotency-Key; uninstall and release send the
// version the screen showed (If-Match). Everything sits under the software root, so every
// software event (live) and every write refetches it.
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call } from './client';
import type { components } from './schema';
import { softwareKeys } from './software';

export type SoftwareInstallation = components['schemas']['SoftwareInstallationOut'];
export type SoftwareAllocation = components['schemas']['SoftwareAllocationOut'];
export type LicenceAllocations = components['schemas']['LicenceAllocationsOut'];
export type AutoAllocated = components['schemas']['AutoAllocatedOut'];

export interface SoftwareInstallationsQuery {
  titleId?: string;
  assetId?: string;
}

export const installationKeys = {
  all: [...softwareKeys.all, 'installations'] as const,
  list: (q: SoftwareInstallationsQuery) => [...softwareKeys.all, 'installations', q] as const,
  allocations: (licenceId: string) =>
    [...softwareKeys.all, 'licences', 'allocations', licenceId] as const,
};

const ifMatch = (version: number) => ({ 'If-Match': `"${String(version)}"` });

/** A title's or an asset's live installations, each with its licence when allocated. */
export function useSoftwareInstallations(query: SoftwareInstallationsQuery, enabled = true) {
  return useInfiniteQuery({
    queryKey: installationKeys.list(query),
    queryFn: ({ pageParam }) =>
      call(
        api.GET('/api/v1/software/installations', {
          params: {
            query: {
              title_id: query.titleId,
              asset_id: query.assetId,
              limit: 50,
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

/** A licence's live allocations and how many it allows (null: unlimited). */
export function useLicenceAllocations(licenceId: string | undefined) {
  return useQuery({
    queryKey: installationKeys.allocations(licenceId ?? ''),
    queryFn: () =>
      call(
        api.GET('/api/v1/software/licences/{licence_id}/allocations', {
          params: { path: { licence_id: licenceId ?? '' } },
        }),
      ),
    enabled: licenceId !== undefined && licenceId !== '',
  });
}

export type InstallationChange =
  | {
      kind: 'install';
      key: string;
      body: components['schemas']['SoftwareInstallationIn'];
    }
  | { kind: 'uninstall'; id: string; version: number }
  | { kind: 'allocate'; key: string; licenceId: string; installationId: string }
  | { kind: 'release'; id: string; version: number }
  | { kind: 'auto_allocate'; key: string; titleId: string };

async function send(change: InstallationChange): Promise<unknown> {
  switch (change.kind) {
    case 'install':
      return call(
        api.POST('/api/v1/software/installations', {
          params: { header: { 'Idempotency-Key': change.key } },
          body: change.body,
        }),
      );
    case 'uninstall':
      return call(
        api.POST('/api/v1/software/installations/{installation_id}/uninstall', {
          params: { header: ifMatch(change.version), path: { installation_id: change.id } },
        }),
      );
    case 'allocate':
      return call(
        api.POST('/api/v1/software/licences/{licence_id}/allocations', {
          params: {
            header: { 'Idempotency-Key': change.key },
            path: { licence_id: change.licenceId },
          },
          body: { installation_id: change.installationId },
        }),
      );
    case 'release':
      return call(
        api.POST('/api/v1/software/allocations/{allocation_id}/release', {
          params: { header: ifMatch(change.version), path: { allocation_id: change.id } },
        }),
      );
    case 'auto_allocate':
      return call(
        api.POST('/api/v1/software/titles/{title_id}/auto-allocate', {
          params: { header: { 'Idempotency-Key': change.key }, path: { title_id: change.titleId } },
        }),
      );
  }
}

/** Any installation or allocation write; everything software shows refetches after (and live). */
export function useInstallationChange() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: send,
    onSettled: () => void queryClient.invalidateQueries({ queryKey: softwareKeys.all }),
  });
}
