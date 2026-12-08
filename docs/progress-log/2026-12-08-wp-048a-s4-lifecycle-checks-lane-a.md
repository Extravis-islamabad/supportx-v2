### 2026-12-08 — WP-048a S4: life cycle checks that say what to fix, and the diagram (lane A)

**Built** (no migration; review: lane C):
- REQ-WF-006: `work_items/domain/versions.py` gains `status_unreachable` (no move leads to the
  status from the first one a person can set, where record creation starts a record),
  `final_status_missing` (nothing reaches a resolved or closed status) and `status_disabled` (a
  move through a turned-off status, named as such rather than "unknown"). System statuses are
  never unreachable. The service passes statuses in the catalogue's order plus the turned-off
  ones. Labels in English, Arabic and Urdu.
- The coordinator's conditions: the new problems block publishing only, like the others (a
  draft saves with them); a published version is never re-checked; every built-in life cycle
  (incident, request, problem, guided analysis) passes the new checks, a parametrized test. The
  showcase seeds no life cycle of its own.
- AC3: the console's problem list names each status and action; the table rows a problem
  concerns are marked.
- REQ-WF-007: Admin › life cycle's draft has a "Show the diagram" switch; the table of moves
  stays in place below it (lane C, #829). The diagram (React Flow through
  `@supportx/flow`, laid out from the first status, mirrored right to left) draws the moves the
  table holds, so a move added in the table or changed in another window shows at once. It loads
  only when opened. The table stays the place to edit and the keyboard path.

**Tests:** domain `test_lifecycle_reach.py` (10); DB `tests/db/test_lifecycle_checks_api.py`
(2: saves, refuses to publish, records still start on the published version; a turned-off
status); console `lifecycle.test.tsx` (+4: names, marked rows, diagram from the table, live from
another window, Arabic); e2e `lifecycle-map.spec.ts` (axe, Arabic).

**Post-R1:** editing moves on the diagram.
