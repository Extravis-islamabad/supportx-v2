import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call } from './client';
import { queryKeys } from './keys';
import type { components } from './schema';

// Cost centres and their financial owners (WP-065 B7; D-231): the active ones for every picker,
// all of them for the admin screen (cost_centres.manage).
export type CostCentre = components['schemas']['CostCentreOut'];
export type CostCentreInput = components['schemas']['CostCentreIn'];
export type CostCentrePatch = components['schemas']['CostCentrePatch'];

const ifMatch = (version: number) => ({ 'If-Match': `"${String(version)}"` });

export function useCostCentres(retired = false, enabled = true) {
  return useQuery({
    queryKey: queryKeys.costCentres.list(retired),
    queryFn: () =>
      call(
        api.GET('/api/v1/organization/cost-centres', {
          params: { query: { retired: retired || undefined } },
        }),
      ),
    enabled,
    staleTime: 60_000,
  });
}

function useSaved() {
  const queryClient = useQueryClient();
  return () => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.costCentres.all });
  };
}

export function useCreateCostCentre() {
  const saved = useSaved();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ body, key }: { body: CostCentreInput; key: string }) =>
      call(
        api.POST('/api/v1/organization/cost-centres', {
          params: { header: { 'Idempotency-Key': key } },
          body,
        }),
      ),
    onSuccess: saved,
  });
}

export function useUpdateCostCentre() {
  const saved = useSaved();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({
      id,
      changes,
      version,
    }: {
      id: string;
      changes: CostCentrePatch;
      version: number;
    }) =>
      call(
        api.PATCH('/api/v1/organization/cost-centres/{cost_centre_id}', {
          params: { path: { cost_centre_id: id }, header: ifMatch(version) },
          body: changes,
        }),
      ),
    onSuccess: saved,
  });
}

export function useDeleteCostCentre() {
  const saved = useSaved();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ id, version }: { id: string; version: number }) =>
      call(
        api.DELETE('/api/v1/organization/cost-centres/{cost_centre_id}', {
          params: { path: { cost_centre_id: id }, header: ifMatch(version) },
        }),
      ),
    onSuccess: saved,
  });
}
