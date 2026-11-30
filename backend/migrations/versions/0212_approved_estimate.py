"""A request's estimate as approved (D-189, D-192; lane A), 0212.

Expand, then one data step per tenant:

- `work_items.approved_estimate` and `approved_estimate_period`: the estimate fixed when the
  approval completes (at submission when none is needed) and again on a re-approval after a
  material change. Fulfilment charges this figure, never a later edit's or a later catalogue
  price's (D-189: "fixed at approval").
- **Backfill:** service requests already approved (or needing no approval) and not yet charged
  take today's `estimated_cost` as the best figure there is. It may already carry an edit made
  after the approval (said in the PR); requests already charged keep their frozen charge.
  Business tables force RLS, so the step runs once per tenant with `app.tenant_id` set (0023).

The downgrade stops while any tenant holds an approved estimate (rule 5h), then drops both.

Revision ID: 0212
Revises: 0205
Created: 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0212"
# main's head when written; re-pointed onto main's head at its queue turn.
down_revision: str | None = "0205"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BACKFILL = """
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        UPDATE work_items
           SET approved_estimate = estimated_cost,
               approved_estimate_period = estimate_period
         WHERE type = 'service_request'
           AND approval_status IN ('approved', 'not_needed')
           AND charged_at IS NULL
           AND estimated_cost IS NOT NULL
           AND approved_estimate IS NULL;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""

GUARD = """
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM work_items WHERE approved_estimate IS NOT NULL) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has approved estimates (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""


def upgrade() -> None:
    """The two columns, their check, then the per-tenant backfill."""
    op.add_column("work_items", sa.Column("approved_estimate", sa.Numeric(14, 2), nullable=True))
    op.add_column("work_items", sa.Column("approved_estimate_period", sa.String(10), nullable=True))
    op.create_check_constraint(
        op.f("ck_work_items_approved_estimate_valid"),
        "work_items",
        "(approved_estimate IS NULL OR approved_estimate >= 0)"
        " AND (approved_estimate_period IS NULL"
        " OR approved_estimate_period IN ('once', 'month', 'year'))",
    )
    op.execute(BACKFILL)


def downgrade() -> None:
    """Back to before (stops while any tenant holds an approved estimate)."""
    op.execute(GUARD)
    op.drop_constraint(op.f("ck_work_items_approved_estimate_valid"), "work_items", type_="check")
    op.drop_column("work_items", "approved_estimate_period")
    op.drop_column("work_items", "approved_estimate")
