import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useMemo } from 'react';

import { queryKeys, usePurchaseOrder, usePurchaseOrders } from '@supportx/api-client';
import { refreshList, refreshRecord, useListChannel, useRecordChannel } from '@supportx/realtime';
import { useLabel } from '@supportx/ui';

import { refName } from './look';

/**
 * Where the phone receiving page (Annexure B item 22) reads its orders: an ADAPTER, so the page
 * never knows which endpoint answers.
 *
 * TODAY it reads the purchase order endpoints (the `to_receive` view and one order), which need
 * purchase_orders.view besides purchase_orders.receive, and their live channels
 * (`purchase_orders` list, `purchase_order:{id}`; rule c). Lane B's B3-3 (12-21) adds receive-only
 * reads for store-keepers who hold receive alone: GET /procurement/receivable-orders (q= number
 * or title, open line counts, no money) and /receivable-orders/{id}, with a `receivable_orders`
 * list channel and a `receivable_order:{id}` channel. When it lands, only this file changes.
 */

/** One order on the "To receive" list, as the page shows it (never money, never raw IDs). */
export interface ReceivableOrder {
  id: string;
  display_id: string;
  title: string;
  vendor: string | null;
  needed_by: string | null;
  /** Lines with something still to come; null when the list doesn't say (today's view). */
  open_lines: number | null;
}

const LIST_KEY = [...queryKeys.purchaseOrders.all, 'list'];

/**
 * Orders waiting to be received, filtered by PO number or title (`q`). Today's list filters by
 * title only on the server, so the adapter reads the `to_receive` view and matches the number and
 * title here, loading the remaining pages while a search is on (the view is short: ordered and
 * partly received orders). B3-3's `q=` does this on the server.
 */
export function useReceivableOrders(q: string, enabled = true) {
  const t = useLabel();
  const list = usePurchaseOrders({ view: 'to_receive' }, enabled);
  const queryClient = useQueryClient();
  useListChannel(
    enabled ? 'purchase_orders' : null,
    (message) => {
      if (message.covered === true) return; // a refresh: `covers` refetched the list
      refreshList(queryClient, LIST_KEY);
      for (const id of message.ids) {
        refreshRecord(queryClient, queryKeys.purchaseOrders.detail(id, false), message);
      }
    },
    { covers: [LIST_KEY] },
  );
  const needle = q.trim().toLocaleLowerCase();
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = list;
  useEffect(() => {
    if (needle !== '' && hasNextPage && !isFetchingNextPage) void fetchNextPage();
  }, [needle, hasNextPage, isFetchingNextPage, fetchNextPage]);
  const orders = useMemo<ReceivableOrder[]>(
    () =>
      (list.data?.pages.flatMap((page) => page.items) ?? [])
        .filter(
          (o) =>
            needle === '' ||
            o.display_id.toLocaleLowerCase().includes(needle) ||
            o.title.toLocaleLowerCase().includes(needle),
        )
        .map((o) => ({
          id: o.id,
          display_id: o.display_id,
          title: o.title,
          vendor: refName(t, o, o.vendor_id),
          needed_by: o.needed_by,
          open_lines: o.line_count == null ? null : (o.lines ?? []).filter(isOpen).length,
        })),
    [list.data, needle, t],
  );
  return {
    orders,
    isPending: list.isPending,
    error: list.error,
    /** Every page is in: a search result (or a scan's match) is final. */
    settled: !list.isPending && !hasNextPage && !isFetchingNextPage,
    hasMore: hasNextPage,
    loadingMore: isFetchingNextPage,
    loadMore: () => void fetchNextPage(),
  };
}

const isOpen = (l: { quantity: number; received_quantity: number }) =>
  l.quantity - l.received_quantity > 0;

/** One order to receive against, with its lines, kept live on the order's channel. */
export function useReceivableOrder(id: string | undefined) {
  const found = usePurchaseOrder(id);
  const queryClient = useQueryClient();
  useRecordChannel(
    'purchase_order',
    id,
    (message) => {
      if (message.covered === true) return; // a refresh: `covers` refetched it
      void queryClient.invalidateQueries({
        queryKey: queryKeys.purchaseOrders.detail(id ?? '', false),
      });
    },
    { covers: [queryKeys.purchaseOrders.detail(id ?? '', false)] },
  );
  return found;
}
