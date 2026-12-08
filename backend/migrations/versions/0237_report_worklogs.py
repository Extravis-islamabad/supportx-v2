"""Worklogs as a report source (REQ-RPT-017), 0237.

One view, built as 0233's are (lanes A and B, 12-08):

- a plain owner view `WITH (security_barrier)`, never `security_invoker`: the reporting role
  reads the view only, never a base table. Base tables force RLS but the owner's policy passes
  every row, so the view filters the tenant itself; an unset or empty `app.tenant_id` matches
  nothing and never raises (`NULLIF(..., '')`);
- granted through `migrations.helpers.grant_report` only (D-168);
- worklogs that count: no draft, neither the worklog nor its record removed;
- the columns a report needs and nothing more: who, what kind, when, how long, billable, and the
  technician cost (minutes x rate, kept at logging time). Never the description (free text) and
  never the rate itself (with the minutes it would give a person's pay rate away; lane B). The
  record's type, group, category and priority come along (one hop, the same module; lane A).

Visibility is the source's, not the view's: a worklog counts only when its record is among the
viewer's visible records of that type (work_items' own rule), and the technician cost only with
view_costs over the list's reach (D-184); per-person figures follow the people rules (D-204).

No data step; nothing is copied.

Revision ID: 0237
Revises: 0230
Created: 2026-12-08
"""

from collections.abc import Sequence

from alembic import op

from migrations.helpers import grant_report

revision: str = "0237"
down_revision: str | None = "0230"  # main's head when drafted; re-pointed at the queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

VIEW = "rpt_work_items_worklog"
BODY = """
    SELECT w.id,
           w.work_item_id,
           i.type AS work_item_type,
           i.group_id,
           i.category_id,
           i.priority,
           w.owner_id,
           w.worklog_type,
           w.started_at,
           w.minutes,
           w.billable,
           w.technician_cost
      FROM work_item_worklogs w
      JOIN work_items i ON i.tenant_id = w.tenant_id AND i.id = w.work_item_id
     WHERE w.tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid
       AND w.draft IS FALSE
       AND w.deleted_at IS NULL
       AND i.deleted_at IS NULL
"""


def upgrade() -> None:
    """Creates the view and lets the reporting role read it (and nothing under it)."""
    # security_barrier (lane B): the view's own filter runs before any condition a caller adds.
    op.execute(f"CREATE VIEW {VIEW} WITH (security_barrier) AS {BODY}")
    grant_report(VIEW)  # SELECT only, through the code-owned helper (D-168)


def downgrade() -> None:
    """Drops the view (worklog reports then say their source is no longer available)."""
    op.execute(f"DROP VIEW IF EXISTS {VIEW}")
