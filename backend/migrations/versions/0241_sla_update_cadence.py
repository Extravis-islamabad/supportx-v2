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
Down also drops `last_public_update_at`, which every staff public reply stamps even without an
update target: it is derived, and can be rebuilt from `work_item_conversations` (the latest
public entry not by the requester), so nothing is lost for good (lane B's #852 note).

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


# Lane B's #852 review: each kind CHECK is swapped without a long lock. It is added NOT VALID
# (no scan while the ALTER holds ACCESS EXCLUSIVE), and validated after that commit, in an
# autocommit block, under SHARE UPDATE EXCLUSIVE: SLA writes go on while a large table is checked.
_ADD = {
    (table, condition): (
        f"ALTER TABLE {table} ADD CONSTRAINT ck_{table}_kind_code CHECK ({condition}) NOT VALID"
    )
    for table in KIND_TABLES
    for condition in (OLD_KINDS, NEW_KINDS)
}
_VALIDATE = {
    table: f"ALTER TABLE {table} VALIDATE CONSTRAINT ck_{table}_kind_code" for table in KIND_TABLES
}


_COLUMNS_ADD = (
    "ALTER TABLE work_items ADD COLUMN IF NOT EXISTS last_public_update_at timestamptz",
    "ALTER TABLE work_items ADD COLUMN IF NOT EXISTS update_due_at timestamptz",
    "ALTER TABLE work_items ADD COLUMN IF NOT EXISTS update_sla_state varchar(20)",
    (
        "ALTER TABLE work_items ADD COLUMN IF NOT EXISTS update_breached boolean"
        " NOT NULL DEFAULT false"
    ),
)


def _kinds(condition: str) -> None:
    """Swap each kind CHECK, NOT VALID (validated by `_validate`, after the commit)."""
    for table in KIND_TABLES:
        op.drop_constraint(op.f(f"ck_{table}_kind_code"), table, type_="check", if_exists=True)
        op.execute(_ADD[table, condition])


def _validate() -> None:
    """Inside an autocommit block: each CHECK checked against the rows, without blocking writes."""
    for table in KIND_TABLES:
        op.execute(_VALIDATE[table])


def upgrade() -> None:
    """The kind, the record's columns, then the index outside the transaction."""
    _kinds(NEW_KINDS)
    # Rerunnable (the coordinator): the CHECKs commit before the version stamp (the autocommit
    # block below), so an upgrade stopped there is finished by running it again.
    for statement in _COLUMNS_ADD:
        op.execute(statement)
    with op.get_context().autocommit_block():
        _validate()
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
    with op.get_context().autocommit_block():
        _validate()
