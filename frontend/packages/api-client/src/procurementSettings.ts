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

// B2: purchase order approval limits (purchase_orders.configure): per currency, bands of an
// order's total (incl. tax) and their stages. Live through the tenant broadcast
// `procurement.approval_limits_changed`.
export type ApprovalLimit = components['schemas']['ApprovalLimitOut'];
export type ApprovalLimitInput = components['schemas']['ApprovalLimitIn'];
export type ApprovalLimitPatch = components['schemas']['ApprovalLimitPatch'];

export const approvalLimitsKey = ['procurement', 'approval-limits'] as const;

/** Every band, by currency then position. */
export function useApprovalLimits(enabled = true) {
  return useQuery({
    queryKey: approvalLimitsKey,
    queryFn: () => call(api.GET('/api/v1/procurement/approval-limits')),
    enabled,
  });
}

/** Add, change (If-Match) or remove (If-Match) a band; the list refetches after each. */
export function useApprovalLimitChange() {
  const queryClient = useQueryClient();
  const refresh = () => void queryClient.invalidateQueries({ queryKey: approvalLimitsKey });
  return useMutation({
    meta: { silent: true },
    mutationFn: async (
      change:
        | { op: 'add'; body: ApprovalLimitInput; key: string }
        | { op: 'change'; id: string; version: number; body: ApprovalLimitPatch }
        | { op: 'remove'; id: string; version: number },
    ) => {
      if (change.op === 'add') {
        return call(
          api.POST('/api/v1/procurement/approval-limits', {
            params: { header: { 'Idempotency-Key': change.key } },
            body: change.body,
          }),
        );
      }
      if (change.op === 'change') {
        return call(
          api.PATCH('/api/v1/procurement/approval-limits/{limit_id}', {
            params: { path: { limit_id: change.id }, header: ifMatch(change.version) },
            body: change.body,
          }),
        );
      }
      await call(
        api.DELETE('/api/v1/procurement/approval-limits/{limit_id}', {
          params: { path: { limit_id: change.id }, header: ifMatch(change.version) },
        }),
      );
      return null;
    },
    onSuccess: refresh,
  });
}
