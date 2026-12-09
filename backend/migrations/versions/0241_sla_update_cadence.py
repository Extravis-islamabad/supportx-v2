"""REQ-SLA-006: the update cadence target (WP-048a; lane A).

A policy can ask for a public update at least every so often per priority ("every 2 hours on
P1"). Each window is its own round of the record's `update` clock: a staff member's public
reply or public note meets the window and opens the next one, so each window's escalation
levels can run again. A missed window is an update breach, counted apart from resolution
breaches (AC3).

Expand only:
- the target kind `update` in the kind CHECKs of `sla_policy_targets`, `sla_targets` and
  `sla_escalation_levels`;
- `work_items.last_public_update_at` (stamped by a staff member's public reply or public note,
  never a requester's reply or a private note), and the record's update stamps
  `update_due_at`, `update_sla_state` and `update_breached`, like the other two targets'.
- The "about to breach / breached" partial index for the new state, built CONCURRENTLY (the
  0135 pattern) so a large `work_items` is not locked for writes.

No new table (so no new RLS), no data step (no record has an update target until a policy
sets one). Down is refused while any tenant has an update target, window or level (rule 5h).

Revision ID: 0241
Revises: 0240 (main's head at its queue turn)
Created: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0241"
down_revision: str | None = "0240"  # main's head at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KIND_TABLES = ("sla_policy_targets", "sla_targets", "sla_escalation_levels")
OLD_KINDS = "kind IN ('first_response', 'resolution')"
NEW_KINDS = "kind IN ('first_response', 'resolution', 'update')"
INDEX = "ix_work_items_tenant_update_sla_state"
COLUMNS = ("last_public_update_at", "update_due_at", "update_sla_state", "update_breached")
GUARD = """
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM sla_policy_targets WHERE kind = 'update')
           OR EXISTS (SELECT 1 FROM sla_targets WHERE kind = 'update')
           OR EXISTS (SELECT 1 FROM sla_escalation_levels WHERE kind = 'update')
        THEN
            RAISE EXCEPTION 'downgrade refused: tenant % uses update cadence targets (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""


def _kinds(condition: str) -> None:
    for table in KIND_TABLES:
        name = f"ck_{table}_kind_code"
        op.drop_constraint(op.f(name), table, type_="check")
        op.create_check_constraint(op.f(name), table, condition)


def upgrade() -> None:
    """The kind, the record's columns, then the index outside the transaction."""
    _kinds(NEW_KINDS)
    op.add_column(
        "work_items", sa.Column("last_public_update_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "work_items", sa.Column("update_due_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("work_items", sa.Column("update_sla_state", sa.String(length=20), nullable=True))
    op.add_column(
        "work_items",
        sa.Column("update_breached", sa.Boolean(), server_default="false", nullable=False),
    )
    with op.get_context().autocommit_block():
        op.create_index(
            INDEX,
            "work_items",
            ["tenant_id", "update_sla_state"],
            postgresql_where=sa.text("update_sla_state IN ('warning', 'breached')"),
            postgresql_concurrently=True,
            if_not_exists=True,
        )


def downgrade() -> None:
    """Refused while any tenant uses the kind; else the columns go and the CHECKs narrow."""
    op.execute(GUARD)
    with op.get_context().autocommit_block():
        op.drop_index(INDEX, table_name="work_items", postgresql_concurrently=True, if_exists=True)
    for column in reversed(COLUMNS):
        op.drop_column("work_items", column)
    _kinds(OLD_KINDS)
