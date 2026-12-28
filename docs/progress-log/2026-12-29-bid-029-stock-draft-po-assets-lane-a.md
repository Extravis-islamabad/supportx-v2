### 2026-12-29 — Low-stock draft purchase order, assets' side (BID-029, lane A)

**Why.** A minimum-stock rule offered "Start a draft purchase request", but nothing made one:
procurement never registered assets' port, and the server only logged it. The coordinator
(29 Dec) had it built, split with lane B (procurement's maker, in the same PR).

**Changed (assets).**
- The port `DraftPurchaseRequests` names the consumable (an order line names it, not the
  product) and passes what procurement can't read itself: the name as shown, the consumable's
  vendor and unit cost, the reorder quantity, and who may request it (the rule's creator, then
  its notify people, each once). It answers a `DraftOutcome`: the new or the already-open
  order's ID, or a reason code.
- The alert asks the maker before recording `assets.stock.low`, so the event carries the order
  (`purchase_order_id`, `purchase_order_created`) or `draft_reason` (additive fields). With no
  maker registered the reason is `stock_draft_unavailable`: never silently none.
- The stock-low notification gains `stock.purchase_order` (what became of it, in words) and
  `stock.purchase_order_link`; the shipped texts add them. The rule form says the quantity is
  ordered in whole units (rounded up). Labels en/ar/ur.

**Tests.** DB: no maker → the reason on the event; with one, the arguments (consumable, name,
quantity, site, requester order), once per alert, again after re-arming, the existing order
reported as not new, and the notification's words and link.
