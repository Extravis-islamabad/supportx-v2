import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';

import { api, call } from './client';
import { ApiError } from './errors';
import { orderKeys } from './orders';
import type { components } from './schema';

// The portal cart (WP-047b S4b-2; REQ-SR-013 AC4): the person's own kept draft of an order, sealed
// on the server. The header shows only its count, from the server; a change elsewhere reaches the
// person's channel as `work_items.draft_changed` for `cart` (form key and version only).

export type CartLine = components['schemas']['RequestOrderLineIn'];
export interface Cart {
  version: number;
  lines: CartLine[];
  /** The cart could not be read back (keys changed): it can only be emptied. */
  unreadable: boolean;
  /** When it is removed if left untouched (the server's keep time), or null with no cart. */
  expiresAt: string | null;
}

export const cartKeys = {
  all: ['cart'] as const,
  cart: ['cart', 'lines'] as const,
  count: ['cart', 'count'] as const,
  offered: ['cart', 'offered'] as const,
};

/** How many items the cart holds (0 with none); never the lines themselves. */
export function useCartCount(enabled = true) {
  return useQuery({
    queryKey: cartKeys.count,
    queryFn: async () => (await call(api.GET('/api/v1/drafts/cart/count', {}))).count,
    enabled,
    meta: { silent: true }, // the header works without it
  });
}

/** The cart, read now: an empty cart at version 0 when there is none. */
export async function readCart(): Promise<Cart> {
  const { data, response } = await api.GET('/api/v1/drafts/{form_key}', {
    params: { path: { form_key: 'cart' } },
  });
  if (response.status === 404) return { version: 0, lines: [], unreadable: false, expiresAt: null };
  if (data === undefined) throw new Error(`cart: ${String(response.status)}`);
  const lines = (data.values as { lines?: CartLine[] } | null)?.lines ?? [];
  return { version: data.version, lines, unreadable: data.unreadable, expiresAt: data.expires_at };
}

/** The cart query, for a page and for `fetchQuery` before a save. */
export const cartQuery = { queryKey: cartKeys.cart, queryFn: readCart };

/** The cart's lines, or an empty cart at version 0 when there is none. */
export function useCart() {
  return useQuery(cartQuery);
}

/** Per line, in order: whether its item is still offered (retired or asking for files: false). */
export function useCartOffered(enabled = true) {
  return useQuery({
    queryKey: cartKeys.offered,
    queryFn: async () => (await call(api.GET('/api/v1/drafts/cart/offered', {}))).offered,
    enabled,
  });
}

/** Check a line as submit would, leaving nothing behind: resolves, or a 422 of its fields. */
export function useCheckCartLine() {
  return useMutation({
    meta: { silent: true }, // the form shows the line's own problems
    mutationFn: (line: CartLine) =>
      call(api.POST('/api/v1/service-requests/orders/check-line', { body: line })),
  });
}

/** Keep the cart's lines (If-Match: the version shown, 0 for a new cart); its new version. */
export function useSaveCart() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true },
    mutationFn: async ({ lines, version }: { lines: CartLine[]; version: number }) =>
      (
        await call(
          api.PUT('/api/v1/drafts/{form_key}', {
            params: {
              path: { form_key: 'cart' },
              header: { 'If-Match': `"${String(version)}"` },
            },
            body: { values: { lines } },
          }),
        )
      ).version,
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: cartKeys.all });
    },
  });
}

/** Submit the cart as one order (one Idempotency-Key per cart page); the cart goes with it. */
export function useSubmitCart() {
  const queryClient = useQueryClient();
  return useMutation({
    meta: { silent: true }, // the page shows the lines' problems and a changed cart
    mutationFn: ({ key, lines, version }: { key: string; lines: CartLine[]; version: number }) =>
      call(
        api.POST('/api/v1/service-requests/orders', {
          params: { header: { 'Idempotency-Key': key } },
          body: { lines, cart_version: version },
        }),
      ),
    onSuccess: (order) => {
      queryClient.setQueryData(orderKeys.detail(order.id), order);
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: cartKeys.all });
    },
  });
}

/** A refusal because the cart changed in another tab (reload it, say so). */
export function isCartChanged(error: unknown): boolean {
  return (
    error instanceof ApiError && error.status === 409 && error.problem?.code === 'cart_changed'
  );
}

/** Empty the cart (one that can't be read back can only be emptied). */
export function useEmptyCart() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () =>
      call(api.DELETE('/api/v1/drafts/{form_key}', { params: { path: { form_key: 'cart' } } })),
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: cartKeys.all });
    },
  });
}
