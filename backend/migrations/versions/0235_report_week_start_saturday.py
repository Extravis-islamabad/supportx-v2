"""Reports' week may start on Saturday (REQ-RPT-028 AC2), 0235.

Expand only: the report settings' week_start check also allows 'saturday' (a user's own setting
has allowed it since 0067). No data step: nothing changes for a tenant until an admin picks it.

The downgrade stops (rule 5h) while any tenant has picked Saturday, as the narrower check would
refuse that row; otherwise it puts the old check back.

Revision ID: 0235
Revises: 0234 (main's head after #776; re-pointed again at its queue turn)
Created: 2026-12-06
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0235"
down_revision: str | None = (
    "0234"  # main's head now (after #776); re-pointed again at its queue turn
)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "report_settings"
# The name 0029 gave it; wrapped in op.f inside each step (op.f needs Alembic's context), so it
# is taken as is, never run through the naming convention again.
CHECK = "ck_report_settings_week_start_code"

GUARD = """
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM report_settings WHERE week_start = 'saturday') THEN
            RAISE EXCEPTION 'downgrade refused: tenant % starts report weeks on Saturday', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""


def upgrade() -> None:
    """Allow Saturday."""
    op.drop_constraint(op.f(CHECK), TABLE, type_="check")
    op.create_check_constraint(op.f(CHECK), TABLE, "week_start IN ('monday', 'sunday', 'saturday')")


def downgrade() -> None:
    """Back to Monday or Sunday only (stops while any tenant uses Saturday)."""
    op.execute(GUARD)
    op.drop_constraint(op.f(CHECK), TABLE, type_="check")
    op.create_check_constraint(op.f(CHECK), TABLE, "week_start IN ('monday', 'sunday')")
