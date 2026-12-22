### 2026-12-22 — Phone receiving on the receive-only reads (lane C)

Follow-up to #1028 (Annexure B item 22). The phone receiving page now reads lane B's
receive-only endpoints (WP-065 B3-3, #1032) instead of the purchase order endpoints, so a
store-keeper who holds `purchase_orders.receive` alone, without `purchase_orders.view`, can
receive goods.

## What changed

- `packages/api-client`: `useReceivableOrders(q)` (GET /procurement/receivable-orders,
  cursor-paged, `q` matched on the server) and `useReceivableOrder(id)` (GET
  /receivable-orders/{id}), their types and `queryKeys.receivableOrders`. `useReceiveGoods` also
  refetches the receive-only reads after a delivery.
- `pages/purchasing/receiving.ts` (the adapter): reads those hooks, live on the
  `receivable_orders` list channel and the `receivable_order:{id}` record channel (rule c). The
  vendor's name and the open line counts come from the server. No client-side filtering now.
- `receiveDraft.ts`, `ReceiveLineCard`, `ReceivedLines`: take the narrower `ReceiptLine`
  (id, kind, item text, quantities), which both the order's line and the receive-only line have.
  The desktop Receive goods dialog is unchanged.
- `ReceiveOrder`: the receive-only read answers 404 once an order is no longer receivable. After
  a delivery or a live update, that now shows "nothing left to receive" and keeps a delivery's
  result on screen, never "not found". A first read that 404s still says not found. A 403 (the
  receive right was taken away; lane B checks it before the lookup) always replaces the form.
- The nav item already needed `purchase_orders.receive` only (#1028).

## Tests

- `receive.test.tsx`: the keeper holds `receive` only. The list never calls the purchase order
  endpoints; the search goes to the server as `q`. New cases: a refetch 404 after a 409 shows
  nothing open; the delivery that fills the order keeps its result; a never-receivable order
  says not found; a 403 on the refetch replaces the form. 29/29 purchasing tests, api-client 42/42, typecheck across all packages.
