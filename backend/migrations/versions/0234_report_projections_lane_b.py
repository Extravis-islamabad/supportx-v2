"""Report projections of people, assets and CIs (ADR-056, lane B), 0234.

ADR-056 lets a report show a related entity's fields (an incident's requester, its asset's
product) without analytics reading another module's tables: the owning module creates a
read-only view of its own entity and the reporting role (supportx_report) reads that view only.

- `rpt_identity_access_person`: the person's key and name, nothing else (D-180: never an
  address, phone, username or identity-provider subject). A name that is an address (a first
  sign-in without a name claim stores the e-mail as the name) reads as empty, the console's
  stand-in, as `masking.shown_name` withholds it. An erased person (D-171) reads as the
  placeholder the erasure job wrote in place of the name ("Erased person <code>"), as the app
  shows them; a deactivated person keeps their name.
- `rpt_assets_asset`: the agreed fields (ADR-056 Consequences), money (price, total, book
  value; offered only with `assets.view_financials`), and as internal columns everything the
  asset list's scope, its grant conditions and ADR-053's rules read, so the projection's row
  predicate is the list's own (`projection_scope.rebound`). No custom fields, notes or
  description.
- `rpt_assets_product_type_tree`: the product types' tree (key and parent only), which an
  ADR-053 type rule's subtree reads. The reporting role has no grant on `asset_product_types`,
  so the projection's moved predicate, and the asset reporting source's rows, read this
  instead (before 0234 an asset report by a viewer with a type rule failed: "permission
  denied for table asset_product_types"). The app may read it too (SELECT only).
- `rpt_cmdb_ci`: the CI reporting source's fields, and as internal columns the rest of what
  the CI list's scope and grant conditions read. No attributes or custom values. (A CI type
  rule's subtree reads `cmdb_ci_types`, which 0200 already grants.)

Plain views, not `security_invoker`: the reporting role must not need the base tables. A view
then reads its tables as its owner (the migrator), whose maintenance policies are `USING
(true)`, so RLS does not narrow it: every view names its tenant itself, from `app.tenant_id`
(unset or empty: no rows, never an error). Removed rows are left out (`deleted_at`), except in
the type tree, which keeps them exactly as the list's subtree query does.

Revision ID: 0234
Revises: 0228 (main's head when written; re-pointed at its queue turn)
Created: 2026-12-06
"""

from collections.abc import Sequence

from alembic import op

from migrations.helpers import grant_app, grant_report, revoke_report

revision: str = "0234"
down_revision: str | None = "0228"  # main's head at its queue turn (0229 → 0228 after #744)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

VIEWS: dict[str, str] = {
    "rpt_identity_access_person": """
        SELECT u.tenant_id,
               u.id,
               CASE WHEN strpos(u.display_name, '@') > 0 THEN '' ELSE u.display_name END
                   AS name
        FROM users u
        WHERE u.tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
          AND u.deleted_at IS NULL
    """,
    "rpt_assets_asset": """
        SELECT a.tenant_id,
               a.id,
               a.tag,
               a.name,
               a.product_id,
               a.product_type_id,
               a.state_id,
               a.site_id,
               a.department_id,
               a.loanable,
               a.acquired_on,
               a.warranty_expires_on,
               a.created_at,
               a.owner_user_id,
               a.purchase_price,
               CASE WHEN a.purchase_price IS NULL AND a.purchase_tax IS NULL THEN NULL
                    ELSE COALESCE(a.purchase_price, 0) + COALESCE(a.purchase_tax, 0)
               END AS purchase_total,
               v.book_value,
               a.managed_by_group_id,
               a.serial_number,
               a.barcode,
               a.vendor_id,
               a.parent_asset_id,
               a.updated_at,
               a.cost_centre,
               a.gl_code
        FROM assets a
        LEFT JOIN asset_valuations v ON v.tenant_id = a.tenant_id AND v.asset_id = a.id
        WHERE a.tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
          AND a.deleted_at IS NULL
    """,
    "rpt_assets_product_type_tree": """
        SELECT t.tenant_id, t.id, t.parent_id
        FROM asset_product_types t
        WHERE t.tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
    """,
    "rpt_cmdb_ci": """
        SELECT c.tenant_id,
               c.id,
               c.name,
               c.type_id,
               c.state_id,
               c.site_id,
               c.business_impact,
               c.criticality,
               c.owner_user_id,
               c.owner_group_id,
               c.managed_by_group_id,
               c.source,
               c.created_at,
               c.display_id,
               c.asset_id,
               c.updated_at
        FROM cmdb_cis c
        WHERE c.tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
          AND c.deleted_at IS NULL
    """,
}


def upgrade() -> None:
    """Creates the views; the reporting role may read them (and still not their tables)."""
    for name, query in VIEWS.items():
        # security_barrier: a caller's condition never runs before the view's own tenant filter,
        # so a non-leakproof function in a report can't see another tenant's rows (#780). The
        # viewer's scope is applied outside, in the compiler's join (visible_rows).
        op.execute(f"CREATE VIEW {name} WITH (security_barrier) AS {query}")
        grant_report(name)
    # The asset reporting source's type subtree reads the tree too, and a source's rows may be
    # run in the app's session as well as the report's: the app reads it (SELECT only).
    grant_app("rpt_assets_product_type_tree", ("SELECT",))


def downgrade() -> None:
    """Drops the views (nothing is stored in them)."""
    for name in reversed(VIEWS):
        revoke_report(name)
        op.execute(f"DROP VIEW {name}")
