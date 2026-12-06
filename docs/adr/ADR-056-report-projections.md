# ADR-056: Related entities in reports through owner-built projections

- **Status:** Proposed (2026-12-06; R1 plan item 2, slice S6). Lane B blocks (data access); the
  owning lanes agree their projections under rule 8 (lane A: work items, organisation; lane B:
  identity_access (people), assets, CMDB). Lane A's review folded in (2026-12-06).
- **Deciders:** Haider (Product Owner), through the coordinator
- **Related:** REQ-RPT-025 (visual query builder, related entities); architecture.md §6.1 (module
  boundaries), §7.2 (RLS); ADR-047 (field access); ADR-050 (sealed fields); ADR-053
  (fine-grained access); D-199 (people in reports); migration 0218 (the reporting role's grants)

## Context

- A report reads one entity through its owning module's `ReportingSource` (rows, fields,
  dimensions), run by the reporting role `supportx_report` in a read-only, time-limited session.
  The role has SELECT only on what owners granted it (0218 and later).
- REQ-RPT-025 AC1 asks for "incidents with the requester's department and the linked asset's
  model": columns from organisation and assets on a work-item report. AC2 asks for one-to-many
  links (incident to tasks) as either a measure per incident or one row per task.
- Rule e: a module never reads another's tables. Analytics may not join `users`,
  `departments` or `assets` itself, and work items may not either.
- The coordinator's conditions (2026-12-06): projections apply ADR-047 field access and sealed
  fields for the viewer, and the reporting role gets grants on projections only, never on base
  tables.

## Decision

1. **A projection is an owner's read-only view of its own entity, keyed by ID.** The owning
   module creates it in its migration as `rpt_<module>_<name>` (for example
   `rpt_identity_access_person`, `rpt_organization_site`, `rpt_assets_asset`): a plain view (not
   `security_invoker`) over its own tables, with an explicit
   `WHERE tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid` (an unset or
   empty setting matches nothing, never raises). Base tables force RLS, but the view runs as its
   owner, so the filter is written into it as any definer's is, and every projection ships with a
   cross-tenant test (tenant A's session sees none of tenant B's rows). Soft-deleted rows stay in
   the view with a `removed` flag, so an old incident still names the site or person it had. Only the key and the columns the owner chooses to expose are in it; never
   a sealed field's column, a secret, a contact detail (D-207's spirit) or a free-text body.
2. **Grants:** `supportx_report` gets SELECT on projections only. A test lists the role's grants
   and fails on any base table outside the existing per-entity grants.
3. **The owner registers it with a projection port** (`app/shared/reporting`):
   `register_projection(name, ReportProjection)`. That gives the view, its key column, its
   fields (type, label key, dimension kind) and a `visible_fields(subject)` hook that returns
   the fields this viewer may see, applying ADR-047 (hidden: absent; masked: absent from
   grouping and filtering, shown masked) and ADR-053 (rows the viewer may not see are filtered
   out by the owner's scope expression). Analytics never decides what a viewer may see.
4. **A source names its relations, not their columns.** The owning source of the base entity
   declares `relations`. Who owns what: people are identity_access's (`rpt_identity_access_person`,
   lane B); sites (id, name, time zone), departments (id, name, site) and groups (id, name) are
   organisation's (lane A). An incident offers, per lane A: requester and technician (person),
   group, site, department, category, and its CIs and assets through work items' own link
   projection; tasks are the one-to-many example. The compiler
   joins `LEFT JOIN rpt_… ON key = source.fk`. Related fields are addressed as
   `requester.department` and go through the same filter DSL, groupings and labels.
5. **One-to-many:** a relation marked `many` (incident → tasks) offers two shapes, as AC2 asks:
   a **measure per base row** (count, latest, earliest; a correlated subquery over the
   projection, aggregated per key), or **one row per child**, which runs as the child's own
   source with the parent's fields as a `one` relation. The preview says how many rows each
   shape gives.
6. **People (D-199):** a projection of people (requester, technician) carries a person's name
   only where D-199 and DSH-040 already allow (`check_people`), and survey sources still name
   no one. Small-group withholding (D-199) applies to the joined result as to any report.
7. **Depth:** one hop from the base entity in R1 (`requester.department`, not
   `requester.department.head`). Deeper paths are later.

## Consequences

- No module reads another's tables; each owner decides exactly what it exposes, and a view is
  reviewable on its own. Adding a related entity is a migration plus a registration in the
  owning module, reviewed by that lane.
- The viewer's field access is applied twice over: by the view's column choice (never sealed or
  secret columns at all) and by `visible_fields(subject)` (per viewer). Exports and schedules
  use the same compile, so they follow.
- A projection is a stable contract: changing or dropping a column is a breaking change for
  saved reports (reports referencing a missing field already say "no longer available").
- Performance: joins are on indexed keys (`tenant_id, id`); the 1-million-incident preview
  target (RPT-039) is checked with the S5 k6 run.

## Alternatives considered

- **Analytics joins base tables itself** with grants on them: breaks rule e and the
  coordinator's grant condition.
- **Each module copies related names into its own rows** (denormalising department names onto
  incidents): stale data, and every owner would duplicate others' fields.
- **`security_invoker` views:** the reporting role would then need SELECT on the base tables,
  which the grant condition forbids.
