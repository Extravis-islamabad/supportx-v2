import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call } from './client';
import { queryKeys } from './keys';
import type { components } from './schema';

// Approvals of other records (ADR-060): purchase orders and asset disposals. The engine lists
// the viewer's own pending rows and decides any of them through one endpoint (WP-065 B2-UI).
export type SubjectApproval = components['schemas']['SubjectApprovalOut'];
export type MySubjectApprovals = components['schemas']['MySubjectApprovalsOut'];
export type SubjectDecision = components['schemas']['DecisionIn'];
export type SubjectDecided = components['schemas']['SubjectDecisionOut'];

/** The cache key of "approvals of other records waiting for me" (My tasks' section). */
export const mySubjectApprovalsKey = ['approvals', 'subjects', 'mine'] as const;

/** Approvals of other records waiting for the signed-in person (any kind the engine returns). */
export function useMySubjectApprovals(enabled = true) {
  return useQuery({
    queryKey: mySubjectApprovalsKey,
    queryFn: () => call(api.GET('/api/v1/approvals/subjects/mine')),
    enabled,
  });
}

/**
 * Approve or reject one approval of another record, by its ID and version (If-Match). The
 * waiting list and the subject's own approval (a purchase order's panel) refetch after it; the
 * live channels tell everyone else.
 */
export function useDecideSubjectApproval() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({
      approvalId,
      version,
      body,
    }: {
      approvalId: string;
      version: number;
      body: SubjectDecision;
    }) =>
      call(
        api.POST('/api/v1/approvals/{approval_id}/decision', {
          params: {
            path: { approval_id: approvalId },
            header: { 'If-Match': `"${String(version)}"` },
          },
          body,
        }),
      ),
    onSuccess: (decided: SubjectDecided) => {
      void queryClient.invalidateQueries({ queryKey: mySubjectApprovalsKey });
      if (decided.subject_kind === 'purchase_order' && decided.subject_id != null) {
        void queryClient.invalidateQueries({
          queryKey: [...queryKeys.purchaseOrders.all, 'approval', decided.subject_id],
        });
      }
      // A disposal's subject is the request, not the asset: every disposal card refetches
      // (WP-065 B9). A vote that leaves the round open sends nothing to the asset's channel.
      if (decided.subject_kind === 'asset_disposal') {
        void queryClient.invalidateQueries({ queryKey: ['assets', 'disposal-request'] });
      }
    },
  });
}
