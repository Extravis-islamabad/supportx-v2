### 2026-12-29 — WP-065 B8: vendor scorecards (lane B)

**Scope.** D-229 (BID-035, BID-040; REQ-PUR-022): each vendor's on-time delivery, contract SLA,
spend and incidents on the items it covers, computed from SupportX's own records over a chosen
period. Built on main's vendors as they are; lane C's vendor fields (VMQA-84, from 9 Jan) come
after. Lane A OK'd the assets port with five conditions (rule 8), all met below.

**Built.**
- `vendor_scorecards` (placeholder migration 9008; RLS forced, tenant first in every index): one
  snapshot per vendor and period (last 90 days, this year, last year) with a monthly trend. The
  downgrade drops it: derived data the next run computes again.
- Measures (`procurement/domain/scorecards.py`, pure): on time = receipt lines taken in on or
  before the order's needed-by, in the tenant's calendar (orders without one left out); SLA =
  incidents resolved within SLA over those with an outcome; spend = matched or accepted invoices
  on base-currency orders, the others counted apart (`spend_excluded`, D-253: never a silent
  zero); tones ≥95 green, 90–95 amber, <90 red; "No data" when nothing counted.
- Incidents through work_items' `incident_counts_by_group` (registered into procurement at
  import) on the vendor's live assets (assets' `assets_by_vendor`: one grouped read, disposed and
  retired included, every vendor answered) and its contracts' items in force each month.
  Procurement batches vendors under the port's item bound; the port chunks inside.
- Nightly: an hourly schedule recomputes each tenant once after its own midnight (paused when
  read-only). On demand: Recalculate now (`vendors.manage`, audited, once a minute).
- Each recompute writes `procurement.vendor_scorecard.computed` (IDs only) in its transaction;
  the list and the vendor's tab follow live.
- API: the list (period, inactive vendors on request, sorted by name or a measure), a vendor's
  three periods; spend, its currency and `spend_excluded` null with `spend_hidden` without
  `purchase_orders.view_costs`, and never sortable then.
- Console: Purchasing › Vendor scorecards and the vendor's Scorecard tab (measures, a trend
  chart, when calculated); labels en/ar/ur.
- An import-linter contract: procurement never imports assets.

**Drill-down (D-229).** On-time and spend open the purchase orders list filtered to the vendor
(`?vendor=`, a chip clears it). Not yet: invoices have no list screen and the incident list can't
filter by a vendor's items, so those measures open the vendor's page meanwhile (Haider's call
whether before 30 Jan, asked through the coordinator).
Category grouping, the kind filter and the owner as reviewer wait for VMQA-84 S1.

**Tests.** Domain unit tests (periods, months, on time in the tenant's zone, tones, sums, no
data); `tests/db/test_vendor_scorecards.py` (RLS, the outbox in the same transaction, on time,
spend and its exclusions and hiding, incidents across contract items and assets and across the
port's chunks, assets_by_vendor, no asset ID in the API, inactive vendors, refresh rights and
audit, idempotent recompute, the nightly run's timing); the 9008 up/down/up test; Vitest for the
page and the tab.
