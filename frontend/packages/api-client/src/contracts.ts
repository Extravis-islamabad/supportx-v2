import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call, rememberEtag } from './client';
import { queryKeys } from './keys';
import type { components } from './schema';

// Contracts (WP-054 S1; REQ-CON-001..005, 012, 015): the list by view, one contract, its covered
// items (paged, never all at once: CON-004 AC2), its lifecycle actions and the types.
export type Contract = components['schemas']['ContractOut'];
export type ContractInput = components['schemas']['ContractIn'];
export type ContractPatch = components['schemas']['ContractPatch'];
export type ContractType = components['schemas']['ContractTypeOut'];
export type ContractTypeInput = components['schemas']['ContractTypeIn'];
export type ContractTypePatch = components['schemas']['ContractTypePatch'];
export type CoveredItemsPage = components['schemas']['CoveredItemsPage'];
export type ContractActionState = components['schemas']['ContractActionStateOut'];
export type ContractView =
  'all' | 'active' | 'expiring_soon' | 'expired' | 'expired_recently' | 'with_renewed' | 'trash';
export type CoveredKind = 'asset' | 'ci';
export type ContractAction = 'activate' | 'cancel';

export interface ContractsQuery {
  view: ContractView;
  search?: string;
  /** The contracts covering one asset or CI (its own Contracts tab). */
  covers?: { kind: CoveredKind; id: string };
  /** A vendor's contracts (its page, REQ-PUR-001 AC1). */
  vendorId?: string;
  limit?: number;
}

const ifMatch = (version: number) => ({ 'If-Match': `"${String(version)}"` });
const contractPath = (id: string) => `/api/v1/procurement/contracts/${id}`;

/** The list's filter: a name search and a vendor, both when both are given. */
function filterOf(query: ContractsQuery): string | undefined {
  const parts = [
    ...(query.search ? [{ field: 'name', op: 'contains', value: query.search }] : []),
    ...(query.vendorId ? [{ field: 'vendor_id', op: 'eq', value: query.vendorId }] : []),
  ];
  if (parts.length === 0) return undefined;
  return JSON.stringify(parts.length === 1 ? parts[0] : { and: parts });
}

export function useContracts(query: ContractsQuery, enabled = true) {
  return useInfiniteQuery({
    queryKey: queryKeys.contracts.list(query),
    queryFn: ({ pageParam }) =>
      call(
        api.GET('/api/v1/procurement/contracts', {
          params: {
            query: {
              view: query.view,
              covers_kind: query.covers?.kind,
              covers_id: query.covers?.id,
              filter: filterOf(query),
              limit: query.limit ?? 50,
              cursor: pageParam ?? undefined,
              include_total: pageParam === null,
            },
          },
        }),
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => (page.has_more ? page.next_cursor : null),
    enabled,
  });
}

export function useContract(id: string | undefined, trashed = false) {
  return useQuery({
    queryKey: queryKeys.contracts.detail(id ?? '', trashed),
    queryFn: () =>
      call(
        api.GET('/api/v1/procurement/contracts/{contract_id}', {
          params: { path: { contract_id: id ?? '' }, query: { trashed: trashed || undefined } },
        }),
      ),
    enabled: id !== undefined,
    retry: false,
  });
}

/** B8 (9014): a contract's last 90 days against its service targets (counts only). */
export type ContractServiceTargets = components['schemas']['ServiceTargetsOut'];

export function useContractServiceTargets(id: string | undefined, enabled = true) {
  return useQuery({
    queryKey: [...queryKeys.contracts.all, 'service-targets', id ?? ''] as const,
    queryFn: () =>
      call(
        api.GET('/api/v1/procurement/contracts/{contract_id}/service-targets', {
          params: { path: { contract_id: id ?? '' } },
        }),
      ),
    enabled: enabled && id !== undefined,
    retry: false,
  });
}

export function useContractTypes(enabled = true) {
  return useQuery({
    queryKey: queryKeys.contracts.types,
    queryFn: () => call(api.GET('/api/v1/procurement/contract-types')),
    enabled,
  });
}

/** One page of a contract's covered items of a kind; the next by `cursor`. */
export function useCoveredItems(id: string, kind: CoveredKind, enabled = true) {
  return useInfiniteQuery({
    queryKey: queryKeys.contracts.items(id, kind),
    queryFn: ({ pageParam }) =>
      call(
        api.GET('/api/v1/procurement/contracts/{contract_id}/items', {
          params: {
            path: { contract_id: id },
            query: { kind, limit: 25, cursor: pageParam ?? undefined },
          },
        }),
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor ?? null,
    enabled,
  });
}

function useContractSaved() {
  const queryClient = useQueryClient();
  return (saved: Contract) => {
    rememberEtag(contractPath(saved.id), `"${String(saved.version)}"`);
    queryClient.setQueryData(queryKeys.contracts.detail(saved.id, false), saved);
    void queryClient.invalidateQueries({ queryKey: [...queryKeys.contracts.all, 'list'] });
    void queryClient.invalidateQueries({
      queryKey: [...queryKeys.contracts.all, 'items', saved.id],
    });
  };
}

export function useCreateContract() {
  const saved = useContractSaved();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ body, key }: { body: ContractInput; key: string }) =>
      call(
        api.POST('/api/v1/procurement/contracts', {
          params: { header: { 'Idempotency-Key': key } },
          body,
        }),
      ),
    onSuccess: saved,
  });
}

export function useUpdateContract(id: string) {
  const saved = useContractSaved();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ changes, version }: { changes: ContractPatch; version: number }) =>
      call(
        api.PATCH('/api/v1/procurement/contracts/{contract_id}', {
          params: { path: { contract_id: id }, header: ifMatch(version) },
          body: changes,
        }),
      ),
    onSuccess: saved,
  });
}

/** Activate or cancel (the server's machine decides; `reason` goes into history). */
export function useContractAction(id: string) {
  const saved = useContractSaved();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({
      action,
      version,
      reason,
    }: {
      action: ContractAction;
      version: number;
      reason?: string;
    }) =>
      call(
        api.POST('/api/v1/procurement/contracts/{contract_id}/{action}', {
          params: { path: { contract_id: id, action }, header: ifMatch(version) },
          body: { reason: reason ?? null },
        }),
      ),
    onSuccess: saved,
  });
}

/** Add or remove covered items by ID (the owning module resolves them; rule e). */
export function useChangeCoveredItems(id: string) {
  const saved = useContractSaved();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({
      kind,
      add,
      remove,
      version,
    }: {
      kind: CoveredKind;
      add: string[];
      remove: string[];
      version: number;
    }) =>
      call(
        api.POST('/api/v1/procurement/contracts/{contract_id}/items', {
          params: { path: { contract_id: id }, header: ifMatch(version) },
          body: { kind, add, remove },
        }),
      ),
    onSuccess: saved,
  });
}

export function useDeleteContract(id: string) {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: (version: number) =>
      call(
        api.DELETE('/api/v1/procurement/contracts/{contract_id}', {
          params: { path: { contract_id: id }, header: ifMatch(version) },
        }),
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.contracts.all });
    },
  });
}

export function useRestoreContract(id: string) {
  const saved = useContractSaved();
  return useMutation({
    meta: { silent: true },
    mutationFn: () =>
      call(
        api.POST('/api/v1/procurement/contracts/{contract_id}/restore', {
          params: { path: { contract_id: id } },
        }),
      ),
    onSuccess: saved,
  });
}

function useTypesSaved() {
  const queryClient = useQueryClient();
  return () => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.contracts.types });
  };
}

/** A tenant's own contract type (REQ-CON-002; contracts.configure). */
export function useCreateContractType() {
  const saved = useTypesSaved();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ body, key }: { body: ContractTypeInput; key: string }) =>
      call(
        api.POST('/api/v1/procurement/contract-types', {
          params: { header: { 'Idempotency-Key': key } },
          body,
        }),
      ),
    onSuccess: saved,
  });
}

/** Rename (a tenant's own), recolour, reorder or retire a type (If-Match). */
export function useUpdateContractType() {
  const saved = useTypesSaved();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({
      id,
      changes,
      version,
    }: {
      id: string;
      changes: ContractTypePatch;
      version: number;
    }) =>
      call(
        api.PATCH('/api/v1/procurement/contract-types/{type_id}', {
          params: { path: { type_id: id }, header: ifMatch(version) },
          body: changes,
        }),
      ),
    onSuccess: saved,
  });
}

/** Remove a tenant's own type that no contract uses (AC2; the server refuses otherwise). */
export function useDeleteContractType() {
  const saved = useTypesSaved();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ id, version }: { id: string; version: number }) =>
      call(
        api.DELETE('/api/v1/procurement/contract-types/{type_id}', {
          params: { path: { type_id: id }, header: ifMatch(version) },
        }),
      ),
    onSuccess: saved,
  });
}

/** One vendor (its page, REQ-PUR-001). */
export function useVendor(id: string | undefined) {
  return useQuery({
    queryKey: [...queryKeys.vendors.all, 'detail', id ?? ''],
    queryFn: () =>
      call(
        api.GET('/api/v1/procurement/vendors/{vendor_id}', {
          params: { path: { vendor_id: id ?? '' } },
        }),
      ),
    enabled: id !== undefined,
    retry: false,
  });
}

export type ContractRenewInput = components['schemas']['RenewIn'];

/** Renew (REQ-CON-007): the next period as a new contract; this one becomes renewed. */
export function useRenewContract(id: string) {
  const saved = useContractSaved();
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ body, version }: { body: ContractRenewInput; version: number }) =>
      call(
        api.POST('/api/v1/procurement/contracts/{contract_id}/renew', {
          params: { path: { contract_id: id }, header: ifMatch(version) },
          body,
        }),
      ),
    onSuccess: (made) => {
      saved(made);
      void queryClient.invalidateQueries({ queryKey: queryKeys.contracts.detail(id, false) });
      void queryClient.invalidateQueries({ queryKey: [...queryKeys.contracts.all, 'renewals'] });
    },
  });
}

/** Every period of a contract's chain, oldest first (the renewals tab, REQ-CON-007 AC1). */
export function useContractRenewals(id: string, enabled = true) {
  return useQuery({
    queryKey: [...queryKeys.contracts.all, 'renewals', id],
    queryFn: () =>
      call(
        api.GET('/api/v1/procurement/contracts/{contract_id}/renewals', {
          params: { path: { contract_id: id } },
        }),
      ),
    enabled,
  });
}
