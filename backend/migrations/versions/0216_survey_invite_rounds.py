"""Survey invites by closure round (survey engine SV2), 0216.

Expand only. `survey_invites.round`: the record's closure round the invite is for (its reopen
count when it closed), so a record sends at most one survey each time it closes; the unique
index (tenant_id, work_item_id, round) for real invites (test sends are never counted) makes a
second concurrent closure a no-op. Existing rows (none are sent before SV2) take round 0.
`survey_invites.record_type`: the record's type when it was sent, so the survey report sources
(lane C, 0218) can split by type without the record's ID; empty on rows from before SV2.
Reversible; RLS unchanged (an existing table).

Revision ID: 0216
Revises: 0208
Created: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0216"
# Re-pointed onto main's head (#660's 0208); again at its queue turn if main moves.
down_revision: str | None = "0208"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "survey_invites"
INDEX = "uq_survey_invites_tenant_item_round"


def upgrade() -> None:
    """The round and record-type columns and the one-invite-per-round index."""
    op.add_column(TABLE, sa.Column("round", sa.Integer(), server_default="0", nullable=False))
    op.add_column(TABLE, sa.Column("record_type", sa.String(40), nullable=True))
    op.create_check_constraint(op.f("ck_survey_invites_round_not_negative"), TABLE, "round >= 0")
    op.create_index(
        INDEX,
        TABLE,
        ["tenant_id", "work_item_id", "round"],
        unique=True,
        postgresql_where=sa.text("NOT is_test"),
    )


def downgrade() -> None:
    """Back to before (the column holds only what this added)."""
    op.drop_index(INDEX, table_name=TABLE)
    op.drop_constraint(op.f("ck_survey_invites_round_not_negative"), TABLE, type_="check")
    op.drop_column(TABLE, "record_type")
    op.drop_column(TABLE, "round")
