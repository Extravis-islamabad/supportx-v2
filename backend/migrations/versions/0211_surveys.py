"""Surveys (survey engine SV1, lane A; ADM-069 to ADM-076, INC-103, PRT-012), 0211.

Expand only, no data step. Seven tables, RLS on each (tenant_id first in every index):

- `survey_definitions`: a survey an admin designs; its editable `draft`, its published version,
  `anonymous` (results never name who answered; Haider, 2026-11-30), `enabled`, `status`.
- `survey_versions`: published versions, never changed (unique per definition and number).
- `survey_counters`: the "every Nth" counters, per definition and optionally per requester.
- `survey_invites`: one sending to a requester for a record; the mail token only as its hash.
- `survey_responses`: one per invite, its level (a scale code) and channel.
- `survey_answers`: coded answers, normalised for reports.
- `survey_free_text`: text answers, kept apart (never granted to reports; erasure clears them).

The downgrade stops while any tenant has a definition (rule 5h), then drops the tables.

Revision ID: 0211
Revises: 0205
Created: 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import SchemaItem

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

revision: str = "0211"
# main's head when written; re-pointed onto main's head at its queue turn.
down_revision: str | None = "0210"  # main's head at its queue turn (#647)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = (
    "survey_definitions",
    "survey_versions",
    "survey_counters",
    "survey_invites",
    "survey_responses",
    "survey_answers",
    "survey_free_text",
)

# Business tables force RLS: the check runs once per tenant (D-113).
GUARD = """
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM survey_definitions) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has surveys (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""


def _common(table: str) -> list[SchemaItem]:
    """The columns and keys every tenant entity has (TenantEntity)."""
    return [
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), server_default="1", nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f(f"fk_{table}_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{table}")),
    ]


def _parent(name: str, column: str, parent: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["tenant_id", column], [f"{parent}.tenant_id", f"{parent}.id"], name=op.f(name)
    )


def _unique_tenant_id(table: str) -> None:
    """(tenant_id, id) unique, so children may point at it with the tenant in the key."""
    op.create_unique_constraint(op.f(f"uq_{table}_tenant_id_id"), table, ["tenant_id", "id"])


def upgrade() -> None:
    """The seven tables, their keys and indexes, RLS, and the app role's grants."""
    op.create_table(
        "survey_definitions",
        *_common("survey_definitions"),
        sa.Column("names", postgresql.JSONB(), nullable=False),
        sa.Column("record_types", postgresql.ARRAY(sa.String(40)), nullable=False),
        sa.Column("status", sa.String(20), server_default="draft", nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("anonymous", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("draft", postgresql.JSONB(), nullable=True),
        sa.Column("published_version", sa.Integer(), nullable=True),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('draft', 'published', 'retired')",
            name=op.f("ck_survey_definitions_status_code"),
        ),
    )
    _unique_tenant_id("survey_definitions")
    op.create_index(
        "ix_survey_definitions_tenant_enabled", "survey_definitions", ["tenant_id", "enabled"]
    )

    op.create_table(
        "survey_versions",
        *_common("survey_versions"),
        sa.Column("definition_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("content", postgresql.JSONB(), nullable=False),
        sa.Column(
            "published_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint(
            "tenant_id",
            "definition_id",
            "number",
            name=op.f("uq_survey_versions_definition_number"),
        ),
        _parent(
            "fk_survey_versions_definition",
            "definition_id",
            "survey_definitions",
        ),
    )

    op.create_table(
        "survey_counters",
        *_common("survey_counters"),
        sa.Column("definition_id", sa.Uuid(), nullable=False),
        sa.Column("requester_id", sa.Uuid(), nullable=True),
        sa.Column("count", sa.BigInteger(), server_default="0", nullable=False),
        _parent(
            "fk_survey_counters_definition",
            "definition_id",
            "survey_definitions",
        ),
    )
    op.create_index(
        "uq_survey_counters_definition_requester",
        "survey_counters",
        [
            "tenant_id",
            "definition_id",
            sa.text("coalesce(requester_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
        ],
        unique=True,
    )

    op.create_table(
        "survey_invites",
        *_common("survey_invites"),
        sa.Column("definition_id", sa.Uuid(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("work_item_id", sa.Uuid(), nullable=False),
        sa.Column("requester_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=True),
        sa.Column(
            "sent_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_test", sa.Boolean(), server_default=sa.false(), nullable=False),
        _parent("fk_survey_invites_work_item", "work_item_id", "work_items"),
        _parent("fk_survey_invites_definition", "definition_id", "survey_definitions"),
    )
    _unique_tenant_id("survey_invites")
    op.create_index(
        "ix_survey_invites_tenant_requester_open",
        "survey_invites",
        ["tenant_id", "requester_id", "answered_at"],
    )
    op.create_index(
        "ix_survey_invites_tenant_item", "survey_invites", ["tenant_id", "work_item_id"]
    )
    op.create_index("uq_survey_invites_token", "survey_invites", ["token_hash"], unique=True)

    op.create_table(
        "survey_responses",
        *_common("survey_responses"),
        sa.Column("invite_id", sa.Uuid(), nullable=False),
        sa.Column("definition_id", sa.Uuid(), nullable=False),
        sa.Column("work_item_id", sa.Uuid(), nullable=False),
        sa.Column("level", sa.String(40), nullable=True),
        sa.Column("channel", sa.String(20), nullable=False),
        sa.Column(
            "answered_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("tenant_id", "invite_id", name=op.f("uq_survey_responses_invite")),
        _parent("fk_survey_responses_invite", "invite_id", "survey_invites"),
    )
    _unique_tenant_id("survey_responses")
    op.create_index(
        "ix_survey_responses_tenant_definition",
        "survey_responses",
        ["tenant_id", "definition_id", "answered_at"],
    )

    op.create_table(
        "survey_answers",
        *_common("survey_answers"),
        sa.Column("response_id", sa.Uuid(), nullable=False),
        sa.Column("question_key", sa.String(40), nullable=False),
        sa.Column("value_code", sa.String(40), nullable=False),
        sa.UniqueConstraint(
            "tenant_id",
            "response_id",
            "question_key",
            "value_code",
            name=op.f("uq_survey_answers_value"),
        ),
        _parent("fk_survey_answers_response", "response_id", "survey_responses"),
    )

    op.create_table(
        "survey_free_text",
        *_common("survey_free_text"),
        sa.Column("response_id", sa.Uuid(), nullable=False),
        sa.Column("question_key", sa.String(40), nullable=False),
        sa.Column("body", sa.Text(), nullable=True),
        sa.UniqueConstraint(
            "tenant_id", "response_id", "question_key", name=op.f("uq_survey_free_text")
        ),
        _parent("fk_survey_free_text_response", "response_id", "survey_responses"),
    )

    for table in TABLES:
        enable_tenant_rls(table)
        enable_actor_audit(table)
        grant_app(table, ("SELECT", "INSERT", "UPDATE"))


def downgrade() -> None:
    """Back to before (stops while any tenant has a survey)."""
    op.execute(GUARD)
    for table in reversed(TABLES):
        op.drop_table(table)
