"""Survey invites by closure round (survey engine SV2), 0216.

Expand only. `survey_invites.round`: the record's closure round the invite is for (its reopen
count when it closed), so a record sends at most one survey each time it closes; the unique
index (tenant_id, work_item_id, round) for real invites (test sends are never counted) makes a
second concurrent closure a no-op. Existing rows (none are sent before SV2) take round 0.
`survey_invites.record_type`: the record's type when it was sent, so the survey report sources
(lane C, 0218) can split by type without the record's ID; empty on rows from before SV2.
`work_item_survey_settings` (D-199): one row per tenant, forced RLS, tenant_id first. Its
`anonymous_min_group` (default 5, 3 to 50) is the fewest responses an anonymous survey's report
group may show; lane C's report sources read it and show smaller groups as "fewer than N".
A test send (REQ-ADM-074, `is_test`) has no record: `survey_invites.work_item_id` and
`survey_responses.work_item_id` may be empty, and a CHECK keeps an invite's empty only when it is
a test (results and reports never count tests).
Reversible: the downgrade drops the settings table and the invite columns, and refuses while
any tenant has a settings row, an invite with a type or a later round, or a test without a
record (rule 5h).

Revision ID: 0216
Revises: 0219
Created: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

revision: str = "0216"
# Re-pointed onto main's head (0219); again at its queue turn if main moves.
down_revision: str | None = "0219"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "survey_invites"
SETTINGS = "work_item_survey_settings"

# Business tables force RLS: the check runs once per tenant (D-113).
GUARD = f"""
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM {SETTINGS})
            OR EXISTS (
                SELECT 1 FROM {TABLE}
                WHERE record_type IS NOT NULL OR round > 0 OR work_item_id IS NULL
            )
            OR EXISTS (SELECT 1 FROM survey_responses WHERE work_item_id IS NULL) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has survey settings or rounds (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""  # noqa: S608 - fixed table names, no input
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
    # A test send has no record (REQ-ADM-074): only a test invite may leave it empty.
    op.alter_column(TABLE, "work_item_id", existing_type=sa.Uuid(), nullable=True)
    op.create_check_constraint(
        op.f("ck_survey_invites_record_unless_test"), TABLE, "is_test OR work_item_id IS NOT NULL"
    )
    op.alter_column("survey_responses", "work_item_id", existing_type=sa.Uuid(), nullable=True)
    op.create_table(
        SETTINGS,
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("anonymous_min_group", sa.Integer(), server_default="5", nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), server_default="1", nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.CheckConstraint(
            "anonymous_min_group BETWEEN 3 AND 50",
            name=op.f(f"ck_{SETTINGS}_anonymous_min_group_range"),
        ),
        sa.PrimaryKeyConstraint("tenant_id", name=op.f(f"pk_{SETTINGS}")),
    )
    enable_tenant_rls(SETTINGS)
    enable_actor_audit(SETTINGS)
    grant_app(SETTINGS, ("SELECT", "INSERT", "UPDATE"))


def downgrade() -> None:
    """Back to before; stops while any tenant has settings, a typed invite or a later round."""
    op.execute(GUARD)
    op.drop_table(SETTINGS)
    op.alter_column("survey_responses", "work_item_id", existing_type=sa.Uuid(), nullable=False)
    op.drop_constraint(op.f("ck_survey_invites_record_unless_test"), TABLE, type_="check")
    op.alter_column(TABLE, "work_item_id", existing_type=sa.Uuid(), nullable=False)
    op.drop_index(INDEX, table_name=TABLE)
    op.drop_constraint(op.f("ck_survey_invites_round_not_negative"), TABLE, type_="check")
    op.drop_column(TABLE, "record_type")
    op.drop_column(TABLE, "round")
