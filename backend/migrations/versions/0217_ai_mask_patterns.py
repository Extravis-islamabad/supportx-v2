"""A tenant's masking patterns and the masking report's counts (WP-059a S2b; REQ-AI-019), 0217.

- `ai_mask_patterns`: patterns a tenant admin adds (an account number, a customer ID format),
  masked in every AI call like the built-in kinds. Only a safe subset of regular expressions is
  accepted (service-side; never stored otherwise). Tenant-scoped with RLS; soft delete; versioned.
- `ai_calls.masked_counts`: how many values of each kind a call masked (`{"EMAIL": 1, ...}`),
  never the values: the masking report sums it per feature and day (REQ-AI-019 AC2).

Reversible: the downgrade refuses while any tenant has a pattern (rule 5h), then drops both.

Revision ID: 0217
Revises: 0225 (main's head at the merge of main, 2026-12-06; re-pointed again at its queue turn)
Created: 2026-12-01
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.helpers import enable_tenant_rls, grant_app

revision: str = "0217"
down_revision: str | None = "0225"  # main's head now (re-pointed again at its queue turn)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PATTERNS = "ai_mask_patterns"


def _audit_columns() -> list[sa.Column[Any]]:  # Any: the columns mix types (timestamps, UUIDs)
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
    ]  # fmt: skip


def upgrade() -> None:
    """The patterns table with RLS, then the counts column."""
    op.create_table(
        PATTERNS,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("pattern", sa.String(length=200), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        *_audit_columns(),
        sa.Column("version", sa.BigInteger(), server_default="1", nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "length(name) BETWEEN 1 AND 80", name=op.f(f"ck_{PATTERNS}_name_length")
        ),
        sa.CheckConstraint(
            "length(pattern) BETWEEN 1 AND 200", name=op.f(f"ck_{PATTERNS}_pattern_length")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f(f"fk_{PATTERNS}_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{PATTERNS}")),
    )  # fmt: skip
    op.create_index(
        f"uq_{PATTERNS}_name",
        PATTERNS,
        ["tenant_id", sa.text("lower(name)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    enable_tenant_rls(PATTERNS)
    grant_app(PATTERNS, ("SELECT", "INSERT", "UPDATE"))  # soft delete only
    op.add_column(
        "ai_calls",
        sa.Column(
            "masked_counts",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )


# Per tenant (business tables force RLS, even for the migrator; see 0023).
_REFUSE_IF_ANY = """
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM ai_mask_patterns) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has AI masking patterns (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""


def downgrade() -> None:
    """Drop both again, only while no tenant has a pattern (rule 5h)."""
    op.execute(_REFUSE_IF_ANY)
    op.drop_column("ai_calls", "masked_counts")
    op.drop_table(PATTERNS)
