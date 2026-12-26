### 2026-12-26 — An asset's building, floor and room (BID-005, lane A, L-a)

**Why.** BID-005 (WP-065) needs an asset's site, building, floor and room, with lists and
reports by them. Main had a site, set only in bulk or by import, plus one free-text location.
The location work moved to lane A on 2026-12-26 (Haider, through the coordinator). This is its
first PR. L-b (an asset held by a location) and L-c (reports by location, department and cost
centre) follow.

**Changed.**
- **Migration 0293:**
  - three nullable columns on `assets`: `building` (100), `floor` (40) and `room` (60), each as
    typed;
  - the report view `rpt_assets_asset` gains `location`, `building`, `floor` and `room` at its
    end, internal, for grant conditions;
  - the downgrade refuses while any asset has one set.
- **assets:**
  - the record API takes and returns them;
  - list fields: `location` (not filterable before) and the three new ones, each filterable and
    sortable;
  - the report source groups by each, named as typed;
  - also bulk edit, copy, merge and import columns.
- **D-157:** a technician working a ticket on the asset may change its building, floor, room and
  location, and still nothing else.
- **Audit:** a change to any of them counts as `relocated`, as a site or location change does.
- **Console:**
  - the asset form gets a site picker (it had none), plus building, floor and room;
  - the record page shows them, and the "Change location" dialog edits all four;
  - optional list columns, bulk edit fields and export columns;
  - labels in en, ar and ur.

**Tests.**
- DB:
  - saved with history, blanks clear, too long refused field by field;
  - filter and sort;
  - a report grouped by building;
  - D-157 lets a technician move it, but not rename it;
  - migration 0293's downgrade refuses while a room is set.
- Unit: every grant-condition field is in the report view.
- Vitest: form body, change body, bulk changes.

**Not in this PR.** The CMDB sync source fields and the search vector. L-b and L-c.
