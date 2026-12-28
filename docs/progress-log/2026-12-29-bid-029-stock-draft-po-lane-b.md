### 2026-12-29 — BID-029: a low stock makes a draft purchase order, procurement's side (lane B)

**Scope.** BID-029, procurement's half (the coordinator, 12-29; plans in lane B's and the
combined lane A plan). Lane A owns the port (`DraftPurchaseRequests`, assets) and the alert;
lane B builds the maker. Backup branch now, PR after 9 Jan. Migration number 9010 is a
placeholder until the coordinator books it.

**Built.**

- `make_stock_draft` (procurement/service/stock_drafts.py, exported with `DraftOutcome`), to
  the port's shape: in the alert's transaction, never committing. Not licensed (`has_feature`)
  → `stock_draft_not_licensed`. An order made for the same stock row still open (draft, waiting,
  rejected, approved, ordered, partly received; not in the trash) → that order, no second one.
  Requester: the first candidate organization's `active_user_ids` accepts (never a disabled or
  erased person); none → `stock_draft_no_requester` with a system audit entry. A quantity no line
  can hold → `stock_draft_quantity_out_of_range`, audited too.
- Vendor: the one passed if live and active; else the latest live, not canceled order's vendor
  for that consumable (a consumable line's product is the consumable, as receiving reads it);
  else none. Currency: what a hand-made order gets; the passed cost (asset base currency, D-253)
  goes on the line only when it is the same, else the buyer enters it.
- The draft: one consumable line, quantity rounded up to whole units, the stock's site, the title
  in the tenant's default language ("Restock: <item> at <site>"), the normal number sequence,
  totals, history (source system) and the created event, through `insert_draft`, now shared with
  `create_order` (its permission checks stay with the person's path).
- Audit `purchase_order.created_from_stock` (IDs only: rule, stock, order). The
  `procurement.purchase_order.changed` event gains an additive `source` ("stock_rule" on these
  drafts, None otherwise); event-schemas.json regenerated.
- Migration 9010: `purchase_orders.vendor_id` nullable with CHECK (status = 'draft' OR vendor_id
  IS NOT NULL); `source_stock_rule_id`, `source_stock_id`; the partial unique index
  (tenant_id, source_stock_id) for live drafts; the downgrade refuses while an order has no vendor.
- Vendor-less drafts: no way out of draft (submit, cancel) until a vendor is chosen, refused at
  the field (`purchase_order_vendor_required`, labelled) and shown as the action's reason; the
  trash still takes them. The API's `vendor_id` is nullable (OpenAPI breaks recorded under
  D-095); the list, the order's header and properties say "No vendor yet"; the edit form may stay
  without a vendor and sends none until one is picked; the order page says a field refusal in
  words. Vendor names, filters and approval summaries skip the empty vendor.
- Labels en/ar/ur: the title, "No vendor yet", the three `stock_draft_reason.<code>` sentences
  for lane A's alert, the field error, the action reason, the audit action.

**Left for lane A.** Registration: assets already imports procurement, so assets registers the
maker (`register_draft_purchase_requests(make_stock_draft)` in `assets/__init__.py`), and the two
`DraftOutcome` classes become one (simplest: assets re-exports procurement's).

**Tests.** Unit: rounding, cost by currency, titles, the vendor rule, open statuses, the outcome's
shape, not licensed, every reason's label. Vitest: "No vendor yet" in the list and on the order,
the form without a vendor, the refused submit in words. DB tests written
(tests/db/test_stock_draft_purchase_orders.py: vendor passed and fallback, vendor-less submit,
dedupe and after received/canceled, requester skipping, no requester audited, not licensed,
currency equal and different, outbox source, RLS and the index, a race, migration up/down/up and
the refused downgrade) and the payload check in test_purchase_orders_api.py; not run here (they
need the shared machine slot).
