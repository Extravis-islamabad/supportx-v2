import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call } from './client';
import { queryKeys } from './keys';
import type { components } from './schema';

// A contract's line items, their entitlements and the work that uses them (WP-065 B6;
// REQ-CON-018, REQ-CON-009). Costs are absent without contracts.view_costs (D-164). Every change
// is made under the CONTRACT's version (If-Match) and bumps it, so the contract is refetched.
export type ContractLines = components['schemas']['ContractLinesOut'];
export type ContractLine = components['schemas']['ContractLineOut'];
export type ContractLineInput = components['schemas']['ContractLineIn'];
export type ContractLinePeriod = ContractLine['period'];
export type ContractEntitlementUnit = ContractLine['entitlement_unit'];

const ifMatch = (version: number) => ({ 'If-Match': `"${String(version)}"` });

/** The cache key of a contract's lines, for live refresh by the contract's channel. */
export function contractLinesKey(contractId: string) {
  return [...queryKeys.contracts.all, 'lines', contractId] as const;
}

/** A contract's lines with their usage now and their linked work (contracts.view). */
export function useContractLines(contractId: string | undefined, enabled = true) {
  return useQuery({
    queryKey: contractLinesKey(contractId ?? ''),
    queryFn: () =>
      call(
        api.GET('/api/v1/procurement/contracts/{contract_id}/lines', {
          params: { path: { contract_id: contractId ?? '' } },
        }),
      ),
    enabled: enabled && contractId !== undefined,
    retry: false,
  });
}

export type ContractLineChange =
  | { op: 'add'; body: ContractLineInput; version: number }
  | { op: 'change'; lineId: string; body: ContractLineInput; version: number }
  | { op: 'remove'; lineId: string; version: number }
  | { op: 'link'; lineId: string; workItemId: string; version: number }
  | { op: 'unlink'; lineId: string; useId: string; version: number };

/** Add, change or remove a line, or link or unlink work, under the contract's version. */
export function useContractLine(contractId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: (change: ContractLineChange): Promise<ContractLines> => {
      const header = ifMatch(change.version);
      const contract_id = contractId;
      switch (change.op) {
        case 'add':
          return call(
            api.POST('/api/v1/procurement/contracts/{contract_id}/lines', {
              params: { path: { contract_id }, header },
              body: change.body,
            }),
          );
        case 'change':
          return call(
            api.PUT('/api/v1/procurement/contracts/{contract_id}/lines/{line_id}', {
              params: { path: { contract_id, line_id: change.lineId }, header },
              body: change.body,
            }),
          );
        case 'remove':
          return call(
            api.DELETE('/api/v1/procurement/contracts/{contract_id}/lines/{line_id}', {
              params: { path: { contract_id, line_id: change.lineId }, header },
            }),
          );
        case 'link':
          return call(
            api.POST('/api/v1/procurement/contracts/{contract_id}/lines/{line_id}/work', {
              params: { path: { contract_id, line_id: change.lineId }, header },
              body: { work_item_id: change.workItemId },
            }),
          );
        case 'unlink':
          return call(
            api.DELETE(
              '/api/v1/procurement/contracts/{contract_id}/lines/{line_id}/work/{use_id}',
              {
                params: {
                  path: { contract_id, line_id: change.lineId, use_id: change.useId },
                  header,
                },
              },
            ),
          );
      }
    },
    onSuccess: (found: ContractLines) => {
      queryClient.setQueryData(contractLinesKey(contractId), found);
      void queryClient.invalidateQueries({
        queryKey: queryKeys.contracts.detail(contractId, false),
      });
    },
  });
}
