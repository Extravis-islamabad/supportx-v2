import { useMutation } from '@tanstack/react-query';

import { api, call } from './client';
import type { components } from './schema';

// PRT-032 (D-143): preview the portal as a person. The handoff is an answer to a mutation only:
// never a query, never kept by the cache (gcTime 0), and only ever put in the address's fragment.

export type PreviewStarted = components['schemas']['UserPreviewStartedOut'];
export type PreviewClaimed = components['schemas']['UserPreviewClaimedOut'];

/** Start a preview (console; Idempotency-Key per attempt; the reauth pop-up when asked). */
export function useStartPreview() {
  return useMutation({
    meta: { silent: true },
    gcTime: 0,
    mutationFn: ({ personId, key }: { personId: string; key: string }) =>
      call(
        api.POST('/api/v1/identity/previews', {
          params: { header: { 'Idempotency-Key': key } },
          body: { person_id: personId },
        }),
      ),
  });
}

/** Open the preview in this portal session with the console's one-time handoff. */
export function useClaimPreview() {
  return useMutation({
    meta: { silent: true },
    gcTime: 0,
    mutationFn: (handoff: string) =>
      call(api.POST('/api/v1/identity/previews/claim', { body: { handoff } })),
  });
}

/** End the preview (never sent with the preview header: the client leaves it off here). */
export function useEndPreview() {
  return useMutation({
    meta: { silent: true },
    mutationFn: (id: string) =>
      call(
        api.POST('/api/v1/identity/previews/{preview_id}/end', {
          params: { path: { preview_id: id } },
        }),
      ),
  });
}
