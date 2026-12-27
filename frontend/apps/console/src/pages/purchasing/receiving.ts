import { useQueryClient } from '@tanstack/react-query';
import { useEffect, useMemo } from 'react';

import {
  queryKeys,
  useReceivableOrder as useReceivableOrderQuery,
  useReceivableOrders as useReceivableOrdersQuery,
} from '@supportx/api-client';
import { refreshList, refreshRecord, useListChannel, useRecordChannel } from '@supportx/realtime';

/**
 * Where the phone receiving page (Annexure B item 22) reads its orders: an ADAPTER, so the page
 * never knows which endpoint answers.
 *
 * It reads lane B's receive-only endpoints (WP-065 B3-3): GET /procurement/receivable-orders
 * (`q=` matches the number or the title on the server, open line counts, no money) and
 * /receivable-orders/{id} (each line's open quantity). Both need purchase_orders.receive alone,
 * so a store-keeper without purchase_orders.view can receive. Live on the `receivable_orders`
 * list channel and the `receivable_order:{id}` record channel (rule c), which carry IDs and the
 * version only.
 */

/** One order on the "To receive" list, as the page shows it (never money, never raw IDs). */
export interface ReceivableOrder {
  id: string;
  display_id: string;
  title: string;
  /** Only these two are receivable (the server's list): shown as the order page shows them. */
  status: 'ordered' | 'partly_received';
  vendor: string | null;
  /** The site the goods go to, by name (never its ID). */
  deliver_to: string | null;
  needed_by: string | null;
  /** Lines with something still to come. */
  open_lines: number;
  /** Units still to come over those lines (no money: Haider 12-25, VMQA-67 A). */
  open_units: number;
}

const LIST_KEY = [...queryKeys.receivableOrders.all, 'list'];

/**
 * Orders waiting to be received, filtered by PO number or title (`q`, matched on the server).
 * While a search is on, the remaining pages of its result load too (the page offers "Load more"
 * only without one), so a scan decides on the whole result.
 */
export function useReceivableOrders(q: string, enabled = true) {
  // The endpoint takes at most 200 characters; a longer paste or scan searches its start.
  const needle = q.trim().slice(0, 200);
  const list = useReceivableOrdersQuery(needle, enabled);
  const queryClient = useQueryClient();
  useListChannel(
    enabled ? 'receivable_orders' : null,
    (message) => {
      if (message.covered === true) return; // a refresh: `covers` refetched the list
      refreshList(queryClient, LIST_KEY);
      for (const id of message.ids) {
        refreshRecord(queryClient, queryKeys.receivableOrders.detail(id), message);
      }
    },
    { covers: [LIST_KEY] },
  );
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = list;
  useEffect(() => {
    if (needle !== '' && hasNextPage && !isFetchingNextPage) void fetchNextPage();
  }, [needle, hasNextPage, isFetchingNextPage, fetchNextPage]);
  const orders = useMemo<ReceivableOrder[]>(
    () =>
      (list.data?.pages.flatMap((page) => page.items) ?? []).map((o) => ({
        id: o.id,
        display_id: o.display_id,
        title: o.title,
        status: o.status === 'partly_received' ? 'partly_received' : 'ordered',
        vendor: o.vendor_name === '' ? null : o.vendor_name,
        deliver_to: o.deliver_site_name,
        needed_by: o.needed_by,
        open_lines: o.open_lines,
        open_units: o.open_units,
      })),
    [list.data],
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

/** One order to receive against, with its open lines, kept live on its receiving channel. */
export function useReceivableOrder(id: string | undefined) {
  const found = useReceivableOrderQuery(id);
  const queryClient = useQueryClient();
  const key = queryKeys.receivableOrders.detail(id ?? '');
  useRecordChannel(
    'receivable_order',
    id,
    (message) => {
      if (message.covered === true) return; // a refresh: `covers` refetched it
      void queryClient.invalidateQueries({ queryKey: key });
    },
    { covers: [key] },
  );
  return found;
}
