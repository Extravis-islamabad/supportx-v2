"""Report projections of organisation and work items (ADR-056, REQ-RPT-025), 0233.

Related entities reach a report through views their owner builds over its own tables, never by
analytics joining another module's tables (rule e). Each view:

- runs as its owner (a plain view, not `security_invoker`): the reporting role needs SELECT on
  the view only, never on a base table. Base tables force RLS, but the owner's policy passes
  every row, so every view filters the tenant itself, as a definer does. An unset or empty
  `app.tenant_id` matches nothing and never raises (`NULLIF(..., '')`);
- carries the key and the columns its owner chose, never a contact detail, a free-text body,
  money or a sealed value;
- organisation's reference views keep removed (soft-deleted) rows so an old incident still names
  its site, but with only the key, the name and `removed`; work items' views leave removed rows
  out.

Organisation (lane A): sites (id, name, time zone), departments (id, name, site) and support
groups (id, name). Work items (lane A): tasks (an incident's one-to-many example: state and
dates, no title, description, owner or cost), and the CI and asset links (no scope of their own:
the compiler applies the CMDB's and assets' row rules through the link's `points_at`).

No data step; nothing is copied.

Revision ID: 0233
Revises: 0234
Created: 2026-12-06
"""

from collections.abc import Sequence

from alembic import op

from migrations.helpers import grant_report

revision: str = "0233"
# main's head when drafted; re-pointed at the queue turn.
down_revision: str | None = "0234"  # main's head at its queue turn (0228 → 0234)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

VIEWS: dict[str, str] = {
    "rpt_organization_site": """
        SELECT id,
               name,
               CASE WHEN deleted_at IS NULL THEN time_zone END AS time_zone,
               deleted_at IS NOT NULL AS removed
          FROM sites
         WHERE tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
    """,
    "rpt_organization_department": """
        SELECT id,
               name,
               CASE WHEN deleted_at IS NULL THEN site_id END AS site_id,
               deleted_at IS NOT NULL AS removed
          FROM departments
         WHERE tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
    """,
    "rpt_organization_group": """
        SELECT id,
               name,
               deleted_at IS NOT NULL AS removed
          FROM support_groups
         WHERE tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
    """,
    "rpt_work_items_task": """
        SELECT id,
               work_item_id,
               status,
               priority,
               required,
               created_at,
               due_at,
               done_at
          FROM work_item_tasks
         WHERE tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
           AND deleted_at IS NULL
    """,
    "rpt_work_items_ci_link": """
        SELECT id,
               work_item_id,
               ci_id
          FROM work_item_cis
         WHERE tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
           AND deleted_at IS NULL
    """,
    "rpt_work_items_asset_link": """
        SELECT id,
               work_item_id,
               asset_id
          FROM work_item_assets
         WHERE tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
           AND deleted_at IS NULL
    """,
}


def upgrade() -> None:
    """Creates the views and lets the reporting role read them (and nothing under them)."""
    for name, body in VIEWS.items():
        # security_barrier (lane B): the view's own filter runs before any condition a caller adds.
        op.execute(f"CREATE VIEW {name} WITH (security_barrier) AS {body}")
        grant_report(name)  # SELECT only, through the code-owned helper (D-168)


def downgrade() -> None:
    """Drops the views (reports naming a related field then say it is no longer available)."""
    for name in reversed(VIEWS):
        op.execute(f"DROP VIEW IF EXISTS {name}")
