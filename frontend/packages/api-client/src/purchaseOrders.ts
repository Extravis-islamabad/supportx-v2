import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call, rememberEtag } from './client';
import { queryKeys } from './keys';
import type { components } from './schema';

// Purchase orders (WP-065 B1; PUR-005..008): the list by view, one order with its lines, its
// lines (changed under the order's version), its actions and the trash. Money (unit prices,
// totals) is absent without purchase_orders.view_costs (D-164): a screen shows nothing then.
export type PurchaseOrder = components['schemas']['PurchaseOrderOut'];
export type PurchaseOrderInput = components['schemas']['PurchaseOrderIn'];
export type PurchaseOrderPatch = components['schemas']['PurchaseOrderPatch'];
export type PurchaseOrderLine = components['schemas']['PoLineOut'];
export type PurchaseOrderLineInput = components['schemas']['PoLineIn'];
export type PurchaseOrderLinePatch = components['schemas']['PoLinePatch'];
export type PurchaseOrderView =
  'all' | 'mine' | 'open' | 'waiting_for_approval' | 'to_receive' | 'closed' | 'trash';
export type PurchaseOrderAction = 'submit' | 'withdraw' | 'mark_ordered' | 'close' | 'cancel';
export type PurchaseOrderLineKind = PurchaseOrderLine['kind'];

export interface PurchaseOrdersQuery {
  view: PurchaseOrderView;
  search?: string;
  /** A vendor's orders (its page; bid item 21, QA-BID-004). */
  vendorId?: string;
  /** The orders raised against a contract (its page; bid item 37, QA-BID-004). */
  contractId?: string;
  limit?: number;
}

/** The list's filter: a title search, a vendor and a contract, all that are given. */
function filterOf(query: PurchaseOrdersQuery): string | undefined {
  const parts = [
    ...(query.search ? [{ field: 'title', op: 'contains', value: query.search }] : []),
    ...(query.vendorId ? [{ field: 'vendor_id', op: 'eq', value: query.vendorId }] : []),
    ...(query.contractId ? [{ field: 'contract_id', op: 'eq', value: query.contractId }] : []),
  ];
  if (parts.length === 0) return undefined;
  return JSON.stringify(parts.length === 1 ? parts[0] : { and: parts });
}

const ifMatch = (version: number) => ({ 'If-Match': `"${String(version)}"` });
const orderPath = (id: string) => `/api/v1/procurement/purchase-orders/${id}`;

export function usePurchaseOrders(query: PurchaseOrdersQuery, enabled = true) {
  return useInfiniteQuery({
    queryKey: queryKeys.purchaseOrders.list(query),
    queryFn: ({ pageParam }) =>
      call(
        api.GET('/api/v1/procurement/purchase-orders', {
          params: {
            query: {
              view: query.view,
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

export function usePurchaseOrder(id: string | undefined, trashed = false) {
  return useQuery({
    queryKey: queryKeys.purchaseOrders.detail(id ?? '', trashed),
    queryFn: () =>
      call(
        api.GET('/api/v1/procurement/purchase-orders/{order_id}', {
          params: { path: { order_id: id ?? '' }, query: { trashed: trashed || undefined } },
        }),
      ),
    enabled: id !== undefined,
    retry: false,
  });
}

/** A vendor's live contracts, for an order's contract picker (needs contracts.view). */
export function useVendorContracts(vendorId: string | undefined, enabled = true) {
  return useQuery({
    queryKey: [...queryKeys.purchaseOrders.all, 'vendor-contracts', vendorId ?? ''],
    queryFn: () =>
      call(
        api.GET('/api/v1/procurement/contracts', {
          params: {
            query: {
              view: 'all',
              filter: JSON.stringify({ field: 'vendor_id', op: 'eq', value: vendorId }),
              limit: 100,
            },
          },
        }),
      ),
    enabled: enabled && vendorId !== undefined,
  });
}

function usePurchaseOrderSaved() {
  const queryClient = useQueryClient();
  return (saved: PurchaseOrder) => {
    rememberEtag(orderPath(saved.id), `"${String(saved.version)}"`);
    queryClient.setQueryData(queryKeys.purchaseOrders.detail(saved.id, false), saved);
    void queryClient.invalidateQueries({ queryKey: [...queryKeys.purchaseOrders.all, 'list'] });
  };
}

export function useCreatePurchaseOrder() {
  const saved = usePurchaseOrderSaved();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ body, key }: { body: PurchaseOrderInput; key: string }) =>
      call(
        api.POST('/api/v1/procurement/purchase-orders', {
          params: { header: { 'Idempotency-Key': key } },
          body,
        }),
      ),
    onSuccess: saved,
  });
}

export function useUpdatePurchaseOrder(id: string) {
  const saved = usePurchaseOrderSaved();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ changes, version }: { changes: PurchaseOrderPatch; version: number }) =>
      call(
        api.PATCH('/api/v1/procurement/purchase-orders/{order_id}', {
          params: { path: { order_id: id }, header: ifMatch(version) },
          body: changes,
        }),
      ),
    onSuccess: saved,
  });
}

/** Add, change or remove one line of a draft, under the order's version (If-Match). */
export function usePurchaseOrderLine(id: string) {
  const saved = usePurchaseOrderSaved();
  return useMutation({
    meta: { silent: true },
    mutationFn: (
      change:
        | { op: 'add'; body: PurchaseOrderLineInput; version: number }
        | { op: 'change'; lineId: string; body: PurchaseOrderLinePatch; version: number }
        | { op: 'remove'; lineId: string; version: number },
    ) => {
      const header = ifMatch(change.version);
      if (change.op === 'add') {
        return call(
          api.POST('/api/v1/procurement/purchase-orders/{order_id}/lines', {
            params: { path: { order_id: id }, header },
            body: change.body,
          }),
        );
      }
      const path = { order_id: id, line_id: change.lineId };
      if (change.op === 'change') {
        return call(
          api.PATCH('/api/v1/procurement/purchase-orders/{order_id}/lines/{line_id}', {
            params: { path, header },
            body: change.body,
          }),
        );
      }
      return call(
        api.DELETE('/api/v1/procurement/purchase-orders/{order_id}/lines/{line_id}', {
          params: { path, header },
        }),
      );
    },
    onSuccess: saved,
  });
}

/** Submit, withdraw, mark ordered, close or cancel (the server's machine decides). */
export function usePurchaseOrderAction(id: string) {
  const saved = usePurchaseOrderSaved();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({
      action,
      version,
      reason,
    }: {
      action: PurchaseOrderAction;
      version: number;
      reason?: string;
    }) =>
      call(
        api.POST('/api/v1/procurement/purchase-orders/{order_id}/{action}', {
          params: { path: { order_id: id, action }, header: ifMatch(version) },
          body: { reason: reason ?? null },
        }),
      ),
    onSuccess: saved,
  });
}

export function useDeletePurchaseOrder(id: string) {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: (version: number) =>
      call(
        api.DELETE('/api/v1/procurement/purchase-orders/{order_id}', {
          params: { path: { order_id: id }, header: ifMatch(version) },
        }),
      ),
    onSuccess: () => {
      queryClient.removeQueries({ queryKey: queryKeys.purchaseOrders.detail(id, false) });
      void queryClient.invalidateQueries({ queryKey: [...queryKeys.purchaseOrders.all, 'list'] });
    },
  });
}

// An order's approval round (WP-065 B2-UI): its stages, who approves each, and the viewer's own
// decidable row. Live on the order's record channel (procurement.purchase_order.approval_changed).
export type PurchaseOrderApproval = components['schemas']['OrderApprovalOut'];

/** The cache key of an order's approval round (the panel; refetched by its live message). */
export function purchaseOrderApprovalKey(orderId: string) {
  return [...queryKeys.purchaseOrders.all, 'approval', orderId] as const;
}

/** An order's latest approval round (purchase_orders.view); round 0: never sent into stages. */
export function usePurchaseOrderApproval(orderId: string | undefined, enabled = true) {
  return useQuery({
    queryKey: purchaseOrderApprovalKey(orderId ?? ''),
    queryFn: () =>
      call(
        api.GET('/api/v1/procurement/purchase-orders/{order_id}/approval', {
          params: { path: { order_id: orderId ?? '' } },
        }),
      ),
    enabled: enabled && orderId !== undefined,
    retry: false,
  });
}

// Goods receipts (WP-065 B3): take a delivery in against an ordered order, list what came.
export type GoodsReceiptInput = components['schemas']['ReceiptIn'];
export type GoodsReceived = components['schemas']['ReceivedOut'];
export type GoodsReceipt = components['schemas']['ReceiptOut'];
export type GoodsReceivedLine = components['schemas']['ReceivedLineOut'];

/** The cache key of an order's receipts, for live refresh by other screens (the Received card). */
export function receiptsKey(orderId: string) {
  return [...queryKeys.purchaseOrders.all, 'receipts', orderId] as const;
}

/** An order's receipts with their lines, oldest first (purchase_orders.view). */
export function useGoodsReceipts(orderId: string | undefined, enabled = true) {
  return useQuery({
    queryKey: receiptsKey(orderId ?? ''),
    queryFn: () =>
      call(
        api.GET('/api/v1/procurement/purchase-orders/{order_id}/receipts', {
          params: { path: { order_id: orderId ?? '' } },
        }),
      ),
    enabled: enabled && orderId !== undefined,
    retry: false,
  });
}

/**
 * Receive one delivery (purchase_orders.receive). Send a fresh key per delivery the person
 * means: a retry with the same key never takes the goods in twice. The order in the answer
 * replaces the cached one (its counts, status and ETag).
 */
export function useReceiveGoods(orderId: string) {
  const saved = usePurchaseOrderSaved();
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: ({ body, key }: { body: GoodsReceiptInput; key: string }) =>
      call(
        api.POST('/api/v1/procurement/purchase-orders/{order_id}/receipts', {
          params: { path: { order_id: orderId }, header: { 'Idempotency-Key': key } },
          body,
        }),
      ),
    onSuccess: (received: GoodsReceived) => {
      saved(received.order);
      void queryClient.invalidateQueries({ queryKey: receiptsKey(orderId) });
      // The receive-only reads hold their own copy of the open counts: refetch them now rather
      // than wait for the receivable_order channel.
      void queryClient.invalidateQueries({ queryKey: queryKeys.receivableOrders.all });
    },
  });
}

// Receive-only reads (WP-065 B3-3): what a store-keeper holding purchase_orders.receive alone may
// see of an order waiting for goods. No money, no purchase_orders.view needed.
export type ReceivableOrder = components['schemas']['ReceivableOrderOut'];
export type ReceivableOrderDetail = components['schemas']['ReceivableOrderDetailOut'];
export type ReceivableLine = components['schemas']['ReceivableLineOut'];

/** Ordered and partly received orders, oldest first; `q` matches the number or the title. */
export function useReceivableOrders(q: string, enabled = true) {
  return useInfiniteQuery({
    queryKey: queryKeys.receivableOrders.list(q),
    queryFn: ({ pageParam }) =>
      call(
        api.GET('/api/v1/procurement/receivable-orders', {
          params: { query: { q: q || undefined, cursor: pageParam ?? undefined, limit: 50 } },
        }),
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
    enabled,
  });
}

/** One order waiting for goods with its lines and what is still open; 404 once not receivable. */
export type ReceivingCodes = components['schemas']['ReceivingCodesOut'];

/**
 * The order's number as a QR code and a Code 128 barcode, for its receiving sheet (Annexure B
 * item 22). SVG images as data: URIs: shown with <img>, never as markup. Same gate as the read.
 */
export function useReceivingCodes(id: string | undefined) {
  return useQuery({
    queryKey: queryKeys.receivableOrders.codes(id ?? ''),
    queryFn: () =>
      call(
        api.GET('/api/v1/procurement/receivable-orders/{order_id}/codes', {
          params: { path: { order_id: id ?? '' } },
        }),
      ),
    enabled: id !== undefined,
    retry: false,
    staleTime: Infinity, // the number never changes
  });
}

export function useReceivableOrder(id: string | undefined) {
  return useQuery({
    queryKey: queryKeys.receivableOrders.detail(id ?? ''),
    queryFn: () =>
      call(
        api.GET('/api/v1/procurement/receivable-orders/{order_id}', {
          params: { path: { order_id: id ?? '' } },
        }),
      ),
    enabled: id !== undefined,
    retry: false,
  });
}
