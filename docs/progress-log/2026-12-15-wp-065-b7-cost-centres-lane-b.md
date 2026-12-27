### 2026-12-15 — WP-065 B7: cost centres with a financial owner (lane B)

Migration 0264. D-231, REQ-PUR-017, REQ-AST-063. Coordinator-approved plan with four conditions (reversible, a per-tenant idempotent data step, the right for admins only, money in groupings by D-164).

- **Cost centres (organization).**
  - Fields: a code, unique per tenant ignoring case; names in en, ar and ur, English required; the financial owner, a person; retired or active.
  - The right is `cost_centres.manage`: admins and the roles they make, never vendor support. It's in the role matrix and the route map.
  - Every signed-in person reads the active list.
  - Removal is refused while any record uses the cost centre, with the count; retire it instead.
  - Admin › Organisation › Cost centres.
- **Records name it by ID.**
  - Assets and charged requests keep the code beside the ID.
  - The asset form picks from the list. Imports, bulk edit and older clients name a cost centre by code or name, and an unknown one is refused.
  - A request's charge resolves its answer once, at charge time, and is never re-resolved; the amount stays the approved estimate (D-189).
- **0264, per tenant with app.tenant_id set, idempotent.**
  - One cost centre per distinct existing text, trimmed and case-folded only ("IT" and " it " are one, "I.T." is another).
  - A text longer than a code is left unmapped, counted in a NOTICE.
  - The IDs are filled in.
  - The downgrade drops everything only while untouched and refuses, naming the tenant, once admins entered a cost centre.
  - It also adds the cost-centre report view and redefines the assets report view with the ID.
- **Reports.** Assets are grouped by cost centre and by its financial owner (a new built-in report). Book value shows only with `assets.view_financials`.
- **Tests.** Migration (folding, rerun, the downgrade both ways), API (rights, uniqueness, owner, retire, in use, assets by ID, code or unknown, RLS), Vitest (the tab, the picker label).
- **Follow-ups (V1).** The purchase order's cost centre (after #968), and a cost-centre picker question type for the catalogue charge-back (lane A).
