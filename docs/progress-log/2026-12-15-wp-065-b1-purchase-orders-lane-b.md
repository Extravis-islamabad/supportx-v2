### 2026-12-15 — WP-065 B1: purchase orders, core (lane B)

The first slice of the DIBPL bid's purchasing (PUR-005..007; D-227..D-233), built to lane C's
mock 09. Migration 0258.

- **Records.** `purchase_orders` (PO-n from the per-tenant counter; vendor, the contract it buys
  under, the requester; cost centre as text until B7; a delivery site by ID and a note; needed
  by; the tenant's currency; a sales tax rate in percent) and `purchase_order_lines` (kind asset,
  consumable, software or service; item text; an optional catalogue product by ID; quantity;
  unit price; received quantity for B3). Subtotal, tax and total are kept on the order by the
  service on every change, so the list can sort and filter on the total. RLS on both, with a
  test that org B sees and changes nothing.
- **Statuses.** Draft, waiting for approval, approved, ordered, partly received, received,
  closed, cancelled, moved only by actions: submit, withdraw, mark ordered, close (short, with
  a reason) and cancel (a reason required; refused once anything has arrived). Until B2 brings
  approval stages (ADR-060), submit approves at once, recorded as a system step. Only a draft's
  fields and lines change; each line change takes the order's version (If-Match).
- **Rights.** `purchase_orders.view`, `.create`, `.edit`, `.cancel`, `.delete`, apart from
  contracts and (B3) receiving. D-164: `purchase_orders.view_costs` is the one right for money.
  Without it, unit prices, line totals, subtotal, tax and total are absent on read (never 0),
  refused on write (403, even clearing a price) and never filtered or sorted on. The history
  records that a price changed, never the amount. No built-in role holds any of them yet.
  Vendor support: Never (commercial; money).
- **Ports for lane A (rule e).** `purchase_order_lines(session, subject, ids)` and
  `contract_refs(session, subject, ids)`, with `restricted` and `gone` and the price only for
  money holders.
- **Screens.** Purchasing in the menu. The list has views (open, waiting for approval, to
  receive, mine, closed, all, trash), a title search and the total for money holders, live. The
  record follows mock 09: header with "Raised by" and created, Items with type, quantity, unit
  price, line total and "x of y" received, and Order and Totals ("Sales tax (18%)") on the side.
  Line editing works on a draft. Labels are in en, ar and ur.
- **Tests.** Domain (the mock's totals to the cent), DB API (numbering, lines under the order's
  version, statuses, references, rights, money, events and audit, ports, RLS), Vitest (the
  screens, money hidden), and a Playwright journey (raise, price with tax, submit, live on a
  second screen).
- **Left for later slices.** The approval card and approve or reject (B2), receiving (B3), a PO
  PDF, a catalogue product picker on lines, and the mock's "PO-2026-0142" number format (PO-n
  kept, as every other record).
