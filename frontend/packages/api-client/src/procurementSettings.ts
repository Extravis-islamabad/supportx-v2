import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call } from './client';
import { ApiError } from './errors';
import { queryKeys } from './keys';
import type { components } from './schema';

// D-234: how the tenant's purchase orders are numbered (purchase_orders.configure).

export type ProcurementSettings = components['schemas']['ProcurementSettingsOut'];
export type ProcurementSettingsPatch = components['schemas']['ProcurementSettingsPatch'];

const ifMatch = (version: number) => ({ 'If-Match': `"${String(version)}"` });

/** The number format and the next number it gives now (nothing reserved). */
export function useProcurementSettings(enabled = true) {
  return useQuery({
    queryKey: queryKeys.procurementSettings,
    queryFn: () => call(api.GET('/api/v1/procurement/settings')),
    enabled,
  });
}

/** Change the fields sent (If-Match; version 0 before the first save). */
export function useUpdateProcurementSettings() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ changes, version }: { changes: ProcurementSettingsPatch; version: number }) =>
      call(
        api.PATCH('/api/v1/procurement/settings', {
          params: { header: ifMatch(version) },
          body: changes,
        }),
      ),
    onSuccess: (saved) => {
      queryClient.setQueryData(queryKeys.procurementSettings, saved);
    },
    onError: (error) => {
      // Someone saved first: fetch theirs, so the form shows what is saved now.
      if (error instanceof ApiError && error.isConflict) {
        void queryClient.invalidateQueries({ queryKey: queryKeys.procurementSettings });
      }
    },
  });
}
