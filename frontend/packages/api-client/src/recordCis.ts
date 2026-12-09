import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call } from './client';
import type { components } from './schema';

// REQ-INC-015, REQ-PRB-006, REQ-CHG-080: the CIs linked to an incident, problem or change
// (work_item_cis, #607), and a change's impact through cmdb's one impact service (REQ-CHG-082,
// REQ-CMDB-011). Under the record's detail key, so the record channel keeps them live (rule 5c).

export type RecordCi = components['schemas']['WorkItemCiOut'];
export type RecordCis = components['schemas']['WorkItemCisOut'];
export type ChangeImpact = components['schemas']['ChangeImpactOut'];
export type ChangeImpactCi = components['schemas']['ChangeImpactCiOut'];
/** The record types that link CIs on their page, by their route prefix. */
export type CiBase = 'incidents' | 'problems' | 'changes';
export type ImpactWay = 'down' | 'up' | 'both';

export const recordCiKeys = {
  of: (base: CiBase, id: string) => [base, 'detail', id, 'cis'] as const,
  // Under the record's 'impact': a link or unlink refreshes it (and a problem's figures).
  impact: (id: string, direction: ImpactWay, depth: number, base: ImpactBase = 'changes') =>
    [base, 'detail', id, 'impact', direction, depth] as const,
};

function listOf(base: CiBase, id: string): Promise<RecordCis> {
  const params = { path: { record_id: id } };
  if (base === 'incidents') return call(api.GET('/api/v1/incidents/{record_id}/cis', { params }));
  if (base === 'problems') return call(api.GET('/api/v1/problems/{record_id}/cis', { params }));
  return call(api.GET('/api/v1/changes/{record_id}/cis', { params }));
}

export function useRecordCis(base: CiBase, id: string, enabled = true) {
  return useQuery({
    queryKey: recordCiKeys.of(base, id),
    queryFn: () => listOf(base, id),
    enabled,
    meta: { silent: true }, // a side panel: the record page reports a record it cannot load
  });
}

export function useLinkCis(base: CiBase, id: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ ciIds, key }: { ciIds: string[]; key: string }) => {
      const params = { path: { record_id: id }, header: { 'Idempotency-Key': key } };
      const body = { ci_ids: ciIds };
      if (base === 'incidents') {
        return call(api.POST('/api/v1/incidents/{record_id}/cis', { params, body }));
      }
      if (base === 'problems') {
        return call(api.POST('/api/v1/problems/{record_id}/cis', { params, body }));
      }
      return call(api.POST('/api/v1/changes/{record_id}/cis', { params, body }));
    },
    onSuccess: (found) => {
      queryClient.setQueryData(recordCiKeys.of(base, id), found);
      void queryClient.invalidateQueries({ queryKey: [base, 'detail', id, 'impact'] });
    },
  });
}

export function useUnlinkCi(base: CiBase, id: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ link }: { link: RecordCi }) => {
      const params = {
        path: { record_id: id, link_id: link.id },
        header: { 'If-Match': `"${String(link.version)}"` },
      };
      if (base === 'incidents') {
        return call(api.DELETE('/api/v1/incidents/{record_id}/cis/{link_id}', { params }));
      }
      if (base === 'problems') {
        return call(api.DELETE('/api/v1/problems/{record_id}/cis/{link_id}', { params }));
      }
      return call(api.DELETE('/api/v1/changes/{record_id}/cis/{link_id}', { params }));
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: [base, 'detail', id, 'cis'] });
      void queryClient.invalidateQueries({ queryKey: [base, 'detail', id, 'impact'] });
    },
  });
}

/** The record types with a CMDB impact view: changes (REQ-CHG-082), problems (REQ-PRB-007). */
export type ImpactBase = 'changes' | 'problems';

/** What the record's CIs reach, by direction and depth, with the open records on them. */
export function useChangeImpact(
  id: string,
  direction: ImpactWay,
  depth: number,
  enabled = true,
  base: ImpactBase = 'changes',
) {
  return useQuery({
    queryKey: recordCiKeys.impact(id, direction, depth, base),
    queryFn: () => {
      const params = { path: { record_id: id }, query: { direction, depth } };
      return base === 'problems'
        ? call(api.GET('/api/v1/problems/{record_id}/ci-impact', { params }))
        : call(api.GET('/api/v1/changes/{record_id}/impact', { params }));
    },
    enabled,
    placeholderData: (previous) => previous,
    meta: { silent: true },
  });
}
