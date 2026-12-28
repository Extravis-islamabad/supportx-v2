import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call } from './client';
import { queryKeys } from './keys';
import type { components } from './schema';

// A purchase order's invoices and the three-way match (WP-065 B5; PUR-011, PUR-012). Invoices
// are money: without purchase_orders.view_costs the server answers 404, so a screen asks only
// when the reader holds it. Every change is made under the ORDER's version (If-Match): it bumps
// the order, so the order is refetched after each one.
export type OrderInvoices = components['schemas']['OrderInvoicesOut'];
export type PurchaseInvoice = components['schemas']['InvoiceOut'];
export type PurchaseInvoiceInput = components['schemas']['InvoiceIn'];
export type InvoiceMatchState = PurchaseInvoice['match_state'];
export type InvoiceMatchReason = PurchaseInvoice['match_reasons'][number];

const ifMatch = (version: number) => ({ 'If-Match': `"${String(version)}"` });

/** The cache key of an order's invoices, for live refresh by the order's channel. */
export function invoicesKey(orderId: string) {
  return [...queryKeys.purchaseOrders.all, 'invoices', orderId] as const;
}

/** An order's live invoices, oldest first, with the invoiced and outstanding amounts. */
export function usePurchaseInvoices(orderId: string | undefined, enabled = true) {
  return useQuery({
    queryKey: invoicesKey(orderId ?? ''),
    queryFn: () =>
      call(
        api.GET('/api/v1/procurement/purchase-orders/{order_id}/invoices', {
          params: { path: { order_id: orderId ?? '' } },
        }),
      ),
    enabled: enabled && orderId !== undefined,
    retry: false,
  });
}

export type InvoiceChange =
  | { op: 'add'; body: PurchaseInvoiceInput; key: string; version: number }
  | { op: 'change'; invoiceId: string; body: PurchaseInvoiceInput; version: number }
  | { op: 'remove'; invoiceId: string; version: number }
  | { op: 'accept' | 'dispute'; invoiceId: string; reason: string; version: number };

/** Enter, change, remove, accept or dispute one invoice, under the order's version. */
export function usePurchaseInvoice(orderId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: (change: InvoiceChange): Promise<OrderInvoices> => {
      const header = ifMatch(change.version);
      if (change.op === 'add') {
        return call(
          api.POST('/api/v1/procurement/purchase-orders/{order_id}/invoices', {
            params: {
              path: { order_id: orderId },
              header: { ...header, 'Idempotency-Key': change.key },
            },
            body: change.body,
          }),
        );
      }
      const path = { order_id: orderId, invoice_id: change.invoiceId };
      if (change.op === 'change') {
        return call(
          api.PUT('/api/v1/procurement/purchase-orders/{order_id}/invoices/{invoice_id}', {
            params: { path, header },
            body: change.body,
          }),
        );
      }
      if (change.op === 'remove') {
        return call(
          api.DELETE('/api/v1/procurement/purchase-orders/{order_id}/invoices/{invoice_id}', {
            params: { path, header },
          }),
        );
      }
      const body = { reason: change.reason };
      return change.op === 'accept'
        ? call(
            api.POST(
              '/api/v1/procurement/purchase-orders/{order_id}/invoices/{invoice_id}/accept',
              { params: { path, header }, body },
            ),
          )
        : call(
            api.POST(
              '/api/v1/procurement/purchase-orders/{order_id}/invoices/{invoice_id}/dispute',
              { params: { path, header }, body },
            ),
          );
    },
    onSuccess: (found: OrderInvoices) => {
      queryClient.setQueryData(invoicesKey(orderId), found);
      // The order's version (and maybe its status) moved with the invoice.
      void queryClient.invalidateQueries({
        queryKey: queryKeys.purchaseOrders.detail(orderId, false),
      });
      void queryClient.invalidateQueries({ queryKey: [...queryKeys.purchaseOrders.all, 'list'] });
    },
  });
}
