### 2026-12-30 — WP-065 B8: contract service targets on the vendor scorecard (lane B)

**Scope.** D-229 (BID-035; Haider 28 Dec: calendar hours): a contract may set a response and a
resolution target in calendar hours; each linked incident or service request (#1141's links) is
measured against the contract's target when set, else against its SLA policy. Plan approved by
the coordinator 29 Dec; lane A's ticket-times port (backup/b8-ticket-times) reviewed and
approved by lane B. Built on a backup branch stacked on #1141, the port and #1135, so 9 Jan is a
re-point only.

**Built.**
- Placeholder migration 9014: `contracts.response_target_hours` / `resolution_target_hours`
  (nullable; 1–8,760; response never after resolution) and `vendor_scorecards.service_targets`
  (JSONB object, default `{}`). Expand only; the downgrade refuses while a target is set (5h).
- Domain (`procurement/domain/contract_sla.py`, pure): contract outcome (met, missed, open, left
  out; an unanswered resolved ticket counts as answered at resolution; a ticket ended unresolved
  is judged at its end), policy outcome from the SLA state and the sticky breached flag, the
  per-measure contract-or-policy basis, the stricter of two contracts, one count per vendor.
- Contracts: the two targets on create, edit and renewal (copied), with field history, audit and
  the contract event; 422 `contract_targets_order`.
- Scorecard: each snapshot stores both measures by basis, from work_items' read (fails closed,
  `vendor_scorecard_unavailable`); the vendor's tab shows "Responded / Resolved within target"
  with the contract/policy split, or "No tickets measured"; #1135's incidents line stays below.
- Contract page: the Service targets card, each target and its last 90 days, worked out on read
  (`GET /procurement/contracts/{id}/service-targets`, contracts.view), refetched live when a
  ticket is linked or unlinked (a route on `work_items.contract_link.changed`, IDs only).
- Labels en/ar/ur; user guide `docs/guides/contract-service-targets.md`.

**Tests.** Domain 30, snapshot and route 4; DB: fields, order 422, renewal, the scorecard
against a fake registered read, the panel, fail closed, and the 9014 migration (up, CHECKs,
refused downgrade); vitest: the form fields, the contract card (live refetch), the scorecard
measures.

**Follow-ups.** Urdu "SLA" through lane C's `Acronym` / `term.sla` once on main; covered items
without a direct link (B8 c) later.
