### 2026-12-06 — ADR-056: organisation's and work items' report projections (lane A, Release 1)

**Built (branch `feat/adr-056-projections`, migration 0233; REQ-RPT-025, for lane C's S6).** Six
owner-built views, each filtering its own tenant (`NULLIF(current_setting('app.tenant_id', true),
'')::uuid`, so an unset or empty setting reads nothing), readable by `supportx_report` and nothing
under them:

- organisation: `rpt_organization_site` (id, name, time zone), `rpt_organization_department`
  (id, name, site) and `rpt_organization_group` (id, name). A removed one keeps its key, name and
  `removed`, and nothing else, so an old incident still names it.
- work items: `rpt_work_items_task` (state, priority, required and dates; never a title,
  description, owner or cost), `rpt_work_items_ci_link` and `rpt_work_items_asset_link`. Removed
  rows are left out.

Registered with lane C's port (`register_projection`) at import, so report workers have them.
Every work item type's source declares its relations: requester and technician (lane B's
`identity_access.person`), group, site, department, and tasks, CIs and assets as `many`. The CI
and asset links name what they point at (`points_at`), so the compiler also applies the CMDB's
and assets' row rules.

**Tests:** pure (relations, no contact, free-text, money or person column, internal parent key
never offered, registration) and DB (cross-tenant, unset and empty tenant, a removed site, the
registered columns match the views, the role's grants).

**Left for later:** "one row per task" waits for a task reporting source (the per-record
measures work now). The category needs no hop: it is already a reference field of the source.
Lane B's person, asset and CI projections are theirs.
