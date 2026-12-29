import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call } from './client';
import { queryKeys } from './keys';
import type { components } from './schema';

// A data-wipe record before disposing of a device that stores data (B9 data-wipe, D-257). The
// asset page's section reads whether one is needed and the record; recording takes an
// Idempotency-Key, changing and removing If-Match on the record's version.

type S = components['schemas'];
export type AssetDisposalWipeCard = S['DisposalWipeCardOut'];
export type AssetDisposalWipe = S['DisposalWipeOut'];
export type AssetDisposalWipeInput = S['DisposalWipeIn'];
export type AssetDataWipeMethod = S['DataWipeMethod'];

const ifMatch = (version: number) => ({ 'If-Match': `"${String(version)}"` });

/**
 * Whether disposing of the asset needs a data-wipe record now (`required`: its type, or one above
 * it, stores data) and the record: the live one, or the one its disposal used (`consumed_at`).
 */
export function useAssetDisposalWipe(assetId: string | undefined, enabled = true) {
  return useQuery({
    queryKey: queryKeys.assets.disposalWipe(assetId ?? ''),
    queryFn: () =>
      call(
        api.GET('/api/v1/assets/{asset_id}/disposal-wipe', {
          params: { path: { asset_id: assetId ?? '' } },
        }),
      ),
    enabled: enabled && assetId !== undefined,
    retry: false,
    meta: { silent: true },
  });
}

/**
 * Record (Idempotency-Key), change or remove (If-Match) the asset's data-wipe record. The section,
 * the disposal card and the history refetch after.
 */
export function useAssetDisposalWipeActions() {
  const queryClient = useQueryClient();
  const refresh = (assetId: string) => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.assets.disposalWipe(assetId) });
    void queryClient.invalidateQueries({ queryKey: queryKeys.assets.history(assetId) });
    void queryClient.invalidateQueries({ queryKey: queryKeys.files.record('asset', assetId) });
  };
  const record = useMutation({
    meta: { silent: true },
    mutationFn: (input: { assetId: string; key: string; body: AssetDisposalWipeInput }) =>
      call(
        api.POST('/api/v1/assets/{asset_id}/disposal-wipe', {
          params: { header: { 'Idempotency-Key': input.key }, path: { asset_id: input.assetId } },
          body: input.body,
        }),
      ),
    onSettled: (_data, _error, input) => {
      refresh(input.assetId);
    },
  });
  const change = useMutation({
    meta: { silent: true },
    mutationFn: (input: { assetId: string; version: number; body: AssetDisposalWipeInput }) =>
      call(
        api.PUT('/api/v1/assets/{asset_id}/disposal-wipe', {
          params: { header: ifMatch(input.version), path: { asset_id: input.assetId } },
          body: input.body,
        }),
      ),
    onSettled: (_data, _error, input) => {
      refresh(input.assetId);
    },
  });
  const remove = useMutation({
    meta: { silent: true },
    mutationFn: (input: { assetId: string; version: number }) =>
      call(
        api.DELETE('/api/v1/assets/{asset_id}/disposal-wipe', {
          params: { header: ifMatch(input.version), path: { asset_id: input.assetId } },
        }),
      ),
    onSettled: (_data, _error, input) => {
      refresh(input.assetId);
    },
  });
  return { record, change, remove };
}
