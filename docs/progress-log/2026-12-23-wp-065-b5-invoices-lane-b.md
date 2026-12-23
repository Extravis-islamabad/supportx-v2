### 2026-12-23 — WP-065 B5: purchase order invoices and the three-way match (lane B)

Plan approved by the coordinator on 12-23 (migration 0285, after 0284), with four conditions:
the new right `purchase_orders.match_invoices` is interim (Haider's 24 Dec report); the payment
reminder goes through the notification engine only and is sent once; the tolerance is a tenant
setting, per tenant, 0 by default, labelled in en/ar/ur; no amounts or vendor contacts in events
or logs.

Built:
- domain/invoices.py (pure): input problems, the match (over_invoiced, price_off, amount_off
  against a percent-or-amount tolerance), the self-accept rule, received ↔ invoice_received.
- po_invoices and po_invoice_lines (0285), changed under the ORDER's version (one invoice can
  change how the next one matches); the status, tolerance columns and the files owner type.
- API under /procurement/purchase-orders/{id}/invoices: list, enter (Idempotency-Key), change,
  remove, accept, dispute; five audit actions; `procurement.invoice.changed` and
  `procurement.invoice.payment_due` (IDs, state and reason codes, days only).
- An hourly reminder sweep: a conditional UPDATE on reminded_on, so it is sent once.
- Console: the Invoices section on the order (match tags and reasons, accept/dispute with a
  reason, files, invoiced and not yet invoiced), the Invoice matching card on the purchasing
  settings page.

Tests: 17 domain, 13 DB API, 3 migration (the parent's checks, up/down/up, the refused
downgrade), 3 vitest; the label, route and permission suites; the route map regenerated.

Cut: payments (PUR-013, LATER), currency conversion, invoice import/OCR.
