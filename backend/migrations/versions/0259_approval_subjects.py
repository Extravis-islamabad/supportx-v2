"""Approvals for other records (ADR-060), 0259.

Expand only. `work_item_approvals` gets the subject an approval is about, so the one engine
decides purchase orders and asset disposals as it does work items:
- `subject_kind` (default `work_item`): a code each module registers (`purchase_order`,
  `asset_disposal`); `subject_id`: the record's ID (a work item's is its `work_item_id`, filled
  here per tenant, and by the model's default for new rows; another kind's is by ID only,
  never a foreign key: rule e).
- `work_item_id` becomes nullable: a `work_item` row has it and no other kind does (a check).
- The own side of another kind's subject, stored on every row as the engine enforces D-216 and
  ADR-060 §5 with them: `requester_id` (who raised it) and `for_id` (whom it is for, where the
  kind has one), same-tenant foreign keys to users. A work item's stay on the work item.
- What the inbox shows without the owning module: `subject_title` and `subject_display_id`,
  as at request time (ADR-060 §8).
- `subject_plan` (JSONB): another kind's stages still to open (approvers and rule each), kept
  on the round's rows so the engine opens the next stage itself.
- an index on (tenant_id, subject_kind, subject_id), built CONCURRENTLY.

The data step runs once per tenant with app.tenant_id set (RLS forced). The downgrade refuses
while any tenant has a row of another kind (rule 5h), then drops the additions; `work_item_id`
is NOT NULL again.

Revision ID: 0259
Revises: 0246 (main's head today; re-pointed at its queue turn)
Created: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0259"
down_revision: str | None = "0246"  # re-pointed to main's head at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "work_item_approvals"
INDEX = "ix_wia_tenant_subject"
CHECKS = (
    # A work item's row points at it; another kind's never does (ADR-060 §2).
    ("subject_work_item", "(subject_kind = 'work_item') = (work_item_id IS NOT NULL)"),
    ("subject_kind_format", "subject_kind ~ '^[a-z][a-z_]{1,39}$'"),
    ("subject_id_set", "subject_kind = 'work_item' OR subject_id IS NOT NULL"),
    (
        "subject_title_length",
        "subject_title IS NULL OR char_length(subject_title) <= 300",
    ),
)
FOREIGN_KEYS = (("fk_wia_requester", "requester_id"), ("fk_wia_for", "for_id"))

# Each tenant's rows are visible only with its app.tenant_id set (RLS FORCE).
_FILL = f"""
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        UPDATE {TABLE} SET subject_id = work_item_id
        WHERE subject_id IS NULL AND work_item_id IS NOT NULL;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""  # noqa: S608 - a fixed table name, no input

_REFUSE_IF_ANY = f"""
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM {TABLE} WHERE subject_kind <> 'work_item') THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has approvals of other records', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""  # noqa: S608 - a fixed table name, no input


def upgrade() -> None:
    """The subject columns, their checks, the data step and the index."""
    op.add_column(
        TABLE,
        sa.Column("subject_kind", sa.String(40), server_default="work_item", nullable=False),
    )
    op.add_column(TABLE, sa.Column("subject_id", sa.Uuid(), nullable=True))
    op.add_column(TABLE, sa.Column("requester_id", sa.Uuid(), nullable=True))
    op.add_column(TABLE, sa.Column("for_id", sa.Uuid(), nullable=True))
    op.add_column(TABLE, sa.Column("subject_title", sa.String(300), nullable=True))
    op.add_column(TABLE, sa.Column("subject_display_id", sa.String(40), nullable=True))
    op.add_column(TABLE, sa.Column("subject_plan", postgresql.JSONB(), nullable=True))
    op.alter_column(TABLE, "work_item_id", existing_type=sa.Uuid(), nullable=True)
    for name, column in FOREIGN_KEYS:
        op.create_foreign_key(name, TABLE, "users", ["tenant_id", column], ["tenant_id", "id"])
    for name, condition in CHECKS:
        op.create_check_constraint(name, TABLE, condition)
    op.execute(_FILL)
    # Built CONCURRENTLY (0241's pattern): a plain build would block writes to every approval.
    with op.get_context().autocommit_block():
        op.create_index(
            INDEX,
            TABLE,
            ["tenant_id", "subject_kind", "subject_id"],
            postgresql_concurrently=True,
            if_not_exists=True,
        )


def downgrade() -> None:
    """Refuses while another kind's rows exist; then drops the additions."""
    op.execute(_REFUSE_IF_ANY)
    with op.get_context().autocommit_block():
        op.drop_index(INDEX, table_name=TABLE, postgresql_concurrently=True, if_exists=True)
    for name, _ in reversed(CHECKS):
        op.drop_constraint(op.f(f"ck_{TABLE}_{name}"), TABLE, type_="check")
    for name, _ in FOREIGN_KEYS:
        op.drop_constraint(name, TABLE, type_="foreignkey")
    op.alter_column(TABLE, "work_item_id", existing_type=sa.Uuid(), nullable=False)
    for column in (
        "subject_plan",
        "subject_display_id",
        "subject_title",
        "for_id",
        "requester_id",
        "subject_id",
        "subject_kind",
    ):
        op.drop_column(TABLE, column)
