### 2026-12-24 — WP-065 B6: contract line items and entitlements with usage (lane B)

Plan approved by the coordinator on 12-24 (migration 0286, after 0285). Conditions: the
incident-side contract link is cut only because DIBPL item 35 has it (B9, 20–21 Jan); the 80 %
notice goes through the notification engine, once per line and period, with a "never twice" test.

Built:
- domain/contract_lines.py (pure): the period window (the term, or each year or month of it from
  the start, a month end clamped), used and remaining (hours from minutes, call-outs whole, use
  past the entitlement shown as over), the alert line, line problems.
- contract_lines and contract_line_uses (0286), changed under the CONTRACT's version.
- API under /procurement/contracts/{id}/lines: list with usage and linked work, add, change,
  remove, link and unlink work; costs only with contracts.view_costs, and refused without it.
- Use fed from linked work through two lane C ports registered by work_items (procurement never
  imports work_items): `worklog_minutes` (hours) and `visible_incidents` (re-checked at link time;
  names only what the reader may open).
- `contract.entitlement_low` through the notification engine, once per line and period (a
  conditional UPDATE), from links and from work_items' worklog events.
- Console: the Line items section on the contract's Details tab, with a used/remaining bar, the
  linked incidents, and add, edit, remove and "Log use" with the incident picker.

Tests: 9 domain, 9 DB API, 1 migration, 2 vitest; the label, route and permission suites.

Cut: entitlement units beyond hours and call-outs; manual usage adjustments; the incident-side
link (item 35, B9).
