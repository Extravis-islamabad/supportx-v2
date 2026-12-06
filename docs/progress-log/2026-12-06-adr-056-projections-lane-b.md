### 2026-12-06 — ADR-056 report projections, lane B (people, assets, CIs; migration 0234)

**Built (branch `feat/adr-056-lane-b-projections`, rebased onto main after the port #773 merged).**
Migration 0234 (on 0228; re-pointed at its queue turn) creates four plain views, each filtered by
`app.tenant_id` itself, as they run as their owner, and granted to `supportx_report` through
`grant_report`:

- `rpt_identity_access_person`: the key and the name only. A name that is an address reads as
  empty. An erased person reads as the job's placeholder, and a deactivated one keeps their name.
- `rpt_assets_asset`: the agreed fields plus money (price, total, book value) and internal scope
  columns.
- `rpt_assets_product_type_tree`: key and parent only, for ADR-053 type rules. The reporting role
  has no grant on `asset_product_types`.
- `rpt_cmdb_ci`: the CI source's fields plus internal columns.

The projections are registered at import as `identity_access.person`, `assets.asset` and
`cmdb.ci`. `visible_rows` is the list's own predicate (`asset_scope`, `ci_scope`, now shared by
the lists) with the base table's columns swapped for the view's by `identity_access.rebound`.
A column missing from the view raises instead of reading the base table.

**Also fixed (the coordinator's go-ahead):** the asset reporting source's rows now read an
ADR-053 type rule's subtree through the tree view (`staff_rows(..., on=REPORT_TABLES)`). Before,
a type-narrowed viewer's asset report would have failed with "permission denied for table
asset_product_types". The list keeps reading the table. The app may read the tree view (SELECT
only), so source rows still run in an app session.

**Tests:** 40 unit tests in `tests/test_report_projections_lane_b.py` pass; they include the
no-drift SQL comparison for 19 subjects. `tests/db/test_report_projections_lane_b.py` has 12 DB
tests and waits for a slot. They cover tenants, no tenant set, removed rows, grants, the real
erasure job, money, the coordinator's state- and group-narrowed LEFT JOIN and correlated count,
and the no-drift check against the lists.

A DB test in `tests/db/test_asset_reports.py` (not run) covers a type-narrowed viewer's report
run as supportx_report, mirroring the CMDB one.

**Open:** the reporting role keeps its older grants on `assets` and `cmdb_cis` (0124, 0200).
