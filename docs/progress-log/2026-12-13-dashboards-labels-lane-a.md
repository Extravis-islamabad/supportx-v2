### 2026-12-13 — Post-POC dashboards and labels bundle (lane A)

**Built** (frontend only, no API or migration change):
- Priority in charts (QA 12-13 C-06, lane C's R3-1; REQ-RPT-044 AC2): a report or dashboard chart
  grouped by priority lists P1 first (the tenant's rank, else P1..P4) and uses the colours every
  list and tag uses, now also when priority is the second grouping (one series per priority:
  P1 was green there). The chart kit takes an optional colour per series.
- Report subtotals (lane C and the coordinator, #918): with subtotals on, each first-grouping
  value's rows stay together in one block, in the order the value first appears, and its subtotal
  follows the block.
- UK spelling (QA 12-13 P-02, P-07, C-15, C-16; lane C's R3-2): "catalog" becomes "catalogue" in
  50 English label values. Keys, Arabic and Urdu are unchanged, and the search keywords keep
  "catalog" so either spelling finds the page.

**Checks:** console and charts tsc; eslint and prettier on the changed files; vitest on the chart
kit (32), the labels package (69), reports, dashboards, SLA policies and incident convert (142),
and the portal catalogue (13).
