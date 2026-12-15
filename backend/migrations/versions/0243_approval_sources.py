"""Why each approval row was opened, so a removed role holder's row can close (work_items).

Expand only, no data step. `work_item_approvals` gets:
- `source_kind`: role | owner | named | fallback; why the row was opened. Rows opened before
  this migration keep NULL and today's behaviour: never closed by a role change (lane B's
  condition 6, a known residual in PROGRESS).
- `source_role`: the role's code when the kind is role. A role's code is made by the server and
  never changes or comes back (disabled roles keep their row; the key is tenant, type, code), so
  the code is as stable as an id would be (lane B).
- `source_ref`: the asset or CI whose owner it was, when the kind is owner. By ID only: the
  assets and CMDB tables are never a foreign key here (rule e). Recorded now; closing those rows
  waits for lane B's owner-changed events.
- an index on (tenant_id, approver_id, state): a person's rows by state, for the removal check,
  built CONCURRENTLY so writes to approvals never wait on it.

The downgrade drops them; rows then behave as before this migration (no data is lost beyond the
reason, which only steers automatic closing).

Revision ID: 0243
Revises: 0242
Created: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0243"
down_revision: str | None = "0242"  # main's head at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "work_item_approvals"
INDEX = "ix_wia_tenant_approver_state"


CHECKS = (
    (
        "source_kind_code",
        "source_kind IS NULL OR source_kind IN ('role', 'owner', 'named', 'fallback')",
    ),
    # A role row names its role and an owner row its record; no other kind carries either.
    ("source_role_kind", "(source_kind IS NOT DISTINCT FROM 'role') = (source_role IS NOT NULL)"),
    ("source_ref_kind", "(source_kind IS NOT DISTINCT FROM 'owner') = (source_ref IS NOT NULL)"),
)


def upgrade() -> None:
    """Adds the three columns, their checks and the index.

    Safe to run again (lane B's #898 review, 0241's pattern): the index's autocommit block
    commits the columns and checks before the version stamp, so a run that stops there leaves
    them in place with the database still at 0242. The rerun adds each column only if missing
    and replaces each check.
    """
    op.add_column(TABLE, sa.Column("source_kind", sa.String(10)), if_not_exists=True)
    op.add_column(TABLE, sa.Column("source_role", sa.String(40)), if_not_exists=True)
    op.add_column(TABLE, sa.Column("source_ref", sa.Uuid()), if_not_exists=True)
    for name, condition in CHECKS:
        op.drop_constraint(op.f(f"ck_{TABLE}_{name}"), TABLE, type_="check", if_exists=True)
        op.create_check_constraint(name, TABLE, condition)
    # Built CONCURRENTLY (0241's pattern): a plain build would block writes to every approval
    # while it runs (lane B).
    with op.get_context().autocommit_block():
        op.create_index(
            INDEX,
            TABLE,
            ["tenant_id", "approver_id", "state"],
            postgresql_concurrently=True,
            if_not_exists=True,
        )


def downgrade() -> None:
    """Drops the index, the checks and the columns."""
    with op.get_context().autocommit_block():
        op.drop_index(INDEX, table_name=TABLE, postgresql_concurrently=True, if_exists=True)
    for check in ("source_ref_kind", "source_role_kind", "source_kind_code"):
        op.drop_constraint(op.f(f"ck_{TABLE}_{check}"), TABLE, type_="check")
    for column in ("source_ref", "source_role", "source_kind"):
        op.drop_column(TABLE, column)
