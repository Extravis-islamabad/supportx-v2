"""AI logging: keeping text, who a call is about, fuller outcomes (WP-059a S4; REQ-AI-032, 034), 0214.

- `ai_settings.store_text` (on): off, a call keeps only its facts (feature, model, tokens,
  outcome), never its masked prompt or answer, from the next call on (REQ-AI-032 AC3).
- `ai_call_people`: the people a call is about (the caller, and the people whose names it masked:
  the record's requester and anyone named), so erasing a person clears the text of every call
  about them, not only the calls they made (REQ-AI-032 AC2; the coordinator's S4 condition 3).
  Tenant-scoped with RLS; rows go with their call.
- `ai_calls.outcome` gains `rejected` and `ignored` (REQ-AI-034), with `edit_ratio` (how much of
  an accepted draft was changed, 0 to 100) and `rating` (-1 or 1, an answer's thumbs). The old
  `discarded` stays valid (expand only; the API now writes `rejected`).

Reversible: the downgrade drops the new columns and table and narrows the outcomes. It refuses,
tenant by tenant, while anything 0214 added holds a tenant's data or choice (rule 5h): a new
outcome, a rating or edit ratio, a row of who a call is about (dropping it would leave erasure
clearing only the calls a person made), or text storage switched off (dropping the column would
silently start storing masked prompts and answers again; 0230 refuses the same way).

Revision ID: 0214
Revises: 0209 (main's head at the merge of main, 2026-12-06; re-pointed again at its queue turn)
Created: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from migrations.helpers import enable_tenant_rls, grant_app

revision: str = "0214"
down_revision: str | None = "0229"  # main's head now (re-pointed again at its queue turn)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PEOPLE = "ai_call_people"
OUTCOME_CHECK = "ck_ai_calls_outcome_code"
OUTCOMES_BEFORE = "('accepted', 'edited', 'discarded')"
OUTCOMES_NOW = "('accepted', 'edited', 'discarded', 'rejected', 'ignored')"


def upgrade() -> None:
    """The setting, the outcome columns, then the people table with RLS."""
    op.add_column(
        "ai_settings",
        sa.Column("store_text", sa.Boolean(), server_default=sa.text("true"), nullable=False),
    )
    op.drop_constraint(op.f(OUTCOME_CHECK), "ai_calls", type_="check")
    op.create_check_constraint(
        op.f(OUTCOME_CHECK), "ai_calls", f"outcome IS NULL OR outcome IN {OUTCOMES_NOW}"
    )
    op.add_column("ai_calls", sa.Column("edit_ratio", sa.SmallInteger(), nullable=True))
    op.add_column("ai_calls", sa.Column("rating", sa.SmallInteger(), nullable=True))
    op.create_check_constraint(
        op.f("ck_ai_calls_edit_ratio_range"),
        "ai_calls",
        "edit_ratio IS NULL OR edit_ratio BETWEEN 0 AND 100",
    )
    op.create_check_constraint(
        op.f("ck_ai_calls_rating_value"), "ai_calls", "rating IS NULL OR rating IN (-1, 1)"
    )
    op.create_table(
        PEOPLE,
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("call_id", sa.Uuid(), nullable=False),
        sa.Column("person_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f(f"fk_{PEOPLE}_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["call_id"], ["ai_calls.id"], name=op.f(f"fk_{PEOPLE}_call_id_ai_calls"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("tenant_id", "call_id", "person_id", name=op.f(f"pk_{PEOPLE}")),
    )  # fmt: skip
    op.create_index(f"ix_{PEOPLE}_tenant_person", PEOPLE, ["tenant_id", "person_id"])
    enable_tenant_rls(PEOPLE)
    grant_app(PEOPLE, ("SELECT", "INSERT"))  # written with the call; erasure clears the call


# Per tenant (business tables force RLS, even for the migrator; see 0023).
_REFUSE_IF_ANY = """
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM ai_calls WHERE outcome IN ('rejected', 'ignored')) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has AI outcomes 0214 added (rule 5h)', t;
        END IF;
        IF EXISTS (
            SELECT 1 FROM ai_calls WHERE rating IS NOT NULL OR edit_ratio IS NOT NULL
        ) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has rated or edited AI answers', t;
        END IF;
        IF EXISTS (SELECT 1 FROM ai_call_people) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has AI calls linked to people', t;
        END IF;
        IF EXISTS (SELECT 1 FROM ai_settings WHERE NOT store_text) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % keeps no AI call text', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""


def downgrade() -> None:
    """Back to the shape before 0214, only while no tenant holds anything it added (rule 5h)."""
    op.execute(_REFUSE_IF_ANY)
    op.drop_table(PEOPLE)
    op.drop_constraint(op.f("ck_ai_calls_rating_value"), "ai_calls", type_="check")
    op.drop_constraint(op.f("ck_ai_calls_edit_ratio_range"), "ai_calls", type_="check")
    op.drop_column("ai_calls", "rating")
    op.drop_column("ai_calls", "edit_ratio")
    op.drop_constraint(op.f(OUTCOME_CHECK), "ai_calls", type_="check")
    op.create_check_constraint(
        op.f(OUTCOME_CHECK), "ai_calls", f"outcome IS NULL OR outcome IN {OUTCOMES_BEFORE}"
    )
    op.drop_column("ai_settings", "store_text")
