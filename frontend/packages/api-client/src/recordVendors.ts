import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call } from './client';
import type { components } from './schema';

// BID-035: the vendors and contracts a ticket concerns (work_item_vendors / work_item_contracts).
// Under the record's detail key, so the record channel keeps them live (rule 5c); the server
// names them as the reader may see them (a removed one `gone`, a contract `restricted`).

export type RecordVendor = components['schemas']['WorkItemVendorOut'];
export type RecordVendors = components['schemas']['WorkItemVendorsOut'];
export type RecordContract = components['schemas']['WorkItemContractOut'];
export type RecordContracts = components['schemas']['WorkItemContractsOut'];
/** The record types that link vendors and contracts on their page, by their route prefix. */
export type VendorLinkBase = 'incidents' | 'service-requests' | 'problems' | 'changes';
type Kind = 'vendors' | 'contracts';

export const recordVendorKeys = {
  of: (base: VendorLinkBase, id: string, kind: Kind) => [base, 'detail', id, kind] as const,
};

// The generated client wants literal paths: one per record type and kind.
const LIST = {
  incidents: {
    vendors: '/api/v1/incidents/{record_id}/vendors',
    contracts: '/api/v1/incidents/{record_id}/contracts',
  },
  'service-requests': {
    vendors: '/api/v1/service-requests/{record_id}/vendors',
    contracts: '/api/v1/service-requests/{record_id}/contracts',
  },
  problems: {
    vendors: '/api/v1/problems/{record_id}/vendors',
    contracts: '/api/v1/problems/{record_id}/contracts',
  },
  changes: {
    vendors: '/api/v1/changes/{record_id}/vendors',
    contracts: '/api/v1/changes/{record_id}/contracts',
  },
} as const;

const ONE = {
  incidents: {
    vendors: '/api/v1/incidents/{record_id}/vendors/{link_id}',
    contracts: '/api/v1/incidents/{record_id}/contracts/{link_id}',
  },
  'service-requests': {
    vendors: '/api/v1/service-requests/{record_id}/vendors/{link_id}',
    contracts: '/api/v1/service-requests/{record_id}/contracts/{link_id}',
  },
  problems: {
    vendors: '/api/v1/problems/{record_id}/vendors/{link_id}',
    contracts: '/api/v1/problems/{record_id}/contracts/{link_id}',
  },
  changes: {
    vendors: '/api/v1/changes/{record_id}/vendors/{link_id}',
    contracts: '/api/v1/changes/{record_id}/contracts/{link_id}',
  },
} as const;

export function useRecordVendors(base: VendorLinkBase, id: string, enabled = true) {
  return useQuery({
    queryKey: recordVendorKeys.of(base, id, 'vendors'),
    queryFn: (): Promise<RecordVendors> =>
      call(api.GET(LIST[base].vendors, { params: { path: { record_id: id } } })),
    enabled,
    meta: { silent: true }, // a side panel: the record page reports a record it cannot load
  });
}

export function useRecordContracts(base: VendorLinkBase, id: string, enabled = true) {
  return useQuery({
    queryKey: recordVendorKeys.of(base, id, 'contracts'),
    queryFn: (): Promise<RecordContracts> =>
      call(api.GET(LIST[base].contracts, { params: { path: { record_id: id } } })),
    enabled,
    meta: { silent: true },
  });
}

/** Link vendors (Idempotency-Key); the answer is the record's vendors as they now are. */
export function useLinkVendors(base: VendorLinkBase, id: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      vendorIds,
      key,
    }: {
      vendorIds: string[];
      key: string;
    }): Promise<RecordVendors> =>
      call(
        api.POST(LIST[base].vendors, {
          params: { path: { record_id: id }, header: { 'Idempotency-Key': key } },
          body: { vendor_ids: vendorIds },
        }),
      ),
    onSuccess: (found) => {
      queryClient.setQueryData(recordVendorKeys.of(base, id, 'vendors'), found);
    },
  });
}

/** Link contracts (Idempotency-Key); the answer is the record's contracts as they now are. */
export function useLinkContracts(base: VendorLinkBase, id: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      contractIds,
      key,
    }: {
      contractIds: string[];
      key: string;
    }): Promise<RecordContracts> =>
      call(
        api.POST(LIST[base].contracts, {
          params: { path: { record_id: id }, header: { 'Idempotency-Key': key } },
          body: { contract_ids: contractIds },
        }),
      ),
    onSuccess: (found) => {
      queryClient.setQueryData(recordVendorKeys.of(base, id, 'contracts'), found);
    },
  });
}

/** Unlink one vendor or contract (If-Match on the link). */
export function useUnlinkVendorOrContract(base: VendorLinkBase, id: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ kind, link }: { kind: Kind; link: { id: string; version: number } }) =>
      call(
        api.DELETE(ONE[base][kind], {
          params: {
            path: { record_id: id, link_id: link.id },
            header: { 'If-Match': `"${String(link.version)}"` },
          },
        }),
      ),
    onSettled: (_data, _error, { kind }) => {
      void queryClient.invalidateQueries({ queryKey: recordVendorKeys.of(base, id, kind) });
    },
  });
}
