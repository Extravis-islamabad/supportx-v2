import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call } from './client';
import { queryKeys } from './keys';
import type { components } from './schema';

// Disposal approval (WP-065 B9; D-232): where the tenant's setting asks for it, disposing of an
// asset is a request, approved on the shared approval engine (ADR-060), then the one-step
// disposal with the approved values locked. The asset page's card reads the latest request; its
// steps (raise, withdraw, complete) and the setting write with Idempotency-Key or If-Match.

type S = components['schemas'];
export type AssetDisposalRequest = S['DisposalRequestOut'];
export type AssetDisposalRequestInput = S['DisposalRequestIn'];
export type AssetDisposalRequestCard = S['DisposalRequestCardOut'];
export type AssetDisposalRequestStatus = S['DisposalRequestStatus'];
export type AssetDisposalApproval = S['DisposalApprovalSettingsOut'];
export type AssetDisposalApprovalInput = S['DisposalApprovalSettingsIn'];
export type AssetDisposalApprovalMode = S['DisposalApprovalMode'];
export type AssetDisposalStageInput = S['DisposalStageIn'];

const ifMatch = (version: number) => ({ 'If-Match': `"${String(version)}"` });

/**
 * An asset's latest disposal request with its approval stages (the asset page's card), and
 * whether disposing of it needs an approved request now (`approval_required`). `request` is null
 * when it has had none (a 200, never a 404: the page reads it before the first click).
 */
export function useAssetDisposalRequest(assetId: string | undefined, enabled = true) {
  return useQuery({
    queryKey: queryKeys.assets.disposalRequest(assetId ?? ''),
    queryFn: () =>
      call(
        api.GET('/api/v1/assets/{asset_id}/disposal-request', {
          params: { path: { asset_id: assetId ?? '' } },
        }),
      ),
    enabled: enabled && assetId !== undefined,
    retry: false,
    meta: { silent: true },
  });
}

/**
 * Raise a disposal request (Idempotency-Key), withdraw one or carry an approved one out (both
 * If-Match on the request). Every asset query refetches after: completing disposes of the asset.
 */
export function useAssetDisposalRequestActions() {
  const queryClient = useQueryClient();
  const refresh = () => void queryClient.invalidateQueries({ queryKey: queryKeys.assets.all });
  const raise = useMutation({
    meta: { silent: true },
    mutationFn: (input: { assetId: string; key: string; body: AssetDisposalRequestInput }) =>
      call(
        api.POST('/api/v1/assets/{asset_id}/disposal-requests', {
          params: { header: { 'Idempotency-Key': input.key }, path: { asset_id: input.assetId } },
          body: input.body,
        }),
      ),
    onSettled: refresh,
  });
  const withdraw = useMutation({
    meta: { silent: true },
    mutationFn: (input: { assetId: string; requestId: string; version: number }) =>
      call(
        api.POST('/api/v1/assets/{asset_id}/disposal-requests/{request_id}/withdraw', {
          params: {
            header: ifMatch(input.version),
            path: { asset_id: input.assetId, request_id: input.requestId },
          },
        }),
      ),
    onSettled: refresh,
  });
  const complete = useMutation({
    meta: { silent: true },
    mutationFn: (input: { assetId: string; requestId: string; version: number }) =>
      call(
        api.POST('/api/v1/assets/{asset_id}/disposal-requests/{request_id}/complete', {
          params: {
            header: ifMatch(input.version),
            path: { asset_id: input.assetId, request_id: input.requestId },
          },
        }),
      ),
    onSettled: refresh,
  });
  return { raise, withdraw, complete };
}

/** The disposal approval setting (config.assets, or assets.view to read). */
export function useAssetDisposalApproval(enabled = true) {
  return useQuery({
    queryKey: queryKeys.assets.disposalApproval,
    queryFn: () => call(api.GET('/api/v1/assets/settings/disposal-approval')),
    enabled,
  });
}

/**
 * Change the setting (If-Match: the asset settings' version, shared with the other settings).
 * The asset settings refetch too, as their version moved.
 */
export function useAssetDisposalApprovalChange() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: (input: { version: number; body: AssetDisposalApprovalInput }) =>
      call(
        api.PATCH('/api/v1/assets/settings/disposal-approval', {
          params: { header: ifMatch(input.version) },
          body: input.body,
        }),
      ),
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.assets.disposalApproval });
      void queryClient.invalidateQueries({ queryKey: queryKeys.assets.settings });
    },
  });
}
