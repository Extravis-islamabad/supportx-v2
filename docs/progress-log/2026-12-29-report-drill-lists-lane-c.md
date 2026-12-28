### 2026-12-29 — Report drills never open the wrong list (lane C)

Lane B found (12-28) that the console's drill drawer fell back to the incident list for any list
it did not know, so a CMDB or consumable-stock report row opened incidents. The coordinator put
the fix before the 3 Jan freeze as its own PR.

## What changed
- **CMDB**: a row opens the CI list with the row's filter (the CI source reports over that
  list's own query and fields); CI records in a report's records view link to the CI.
- **Consumable stock**: its list takes no report filter, so the source sets the new
  `ReportingSource.drills_by_cell`; the run says `drill_by_cell` and a row opens the report's own
  stock records of its cell (the source's scope and fields), as an hour grouping does.
- **Anything else**: a list the drawer cannot open says "These records cannot be listed from
  this chart yet."; only an incident report opens the incident list.
- **Guard**: `backend/tests/test_report_drill_lists.py` (no database) fails when a source's
  `list_path` is not a drawer list, not in `NO_DRILL_LISTS` and does not drill by cell.

## Tests
Guard and flag 3; Vitest reports (CMDB drill, unknown list); app suite 1466 passed.
