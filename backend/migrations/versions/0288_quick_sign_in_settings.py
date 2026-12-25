"""D-245: a QA tenant's dev-only quick sign-in switch (and room for its sealed credentials).

`quick_sign_in_settings`: one row per tenant (no row: off). `enabled` turns the quick sign-in on
for that tenant, which the app allows only for a tenant on the configured non-production list;
`credentials_sealed` holds the personas' password and authenticator key sealed with the ADR-048
key ring (D-245 PR 2; empty until then). RLS forced, actor audit, as 0281.

Revision ID: 0288
Revises: 0286 (main's head; re-pointed at its queue turn, after #974's 0287)
Created: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

revision: str = "0288"
down_revision: str | None = "0286"  # main's head; re-pointed at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "quick_sign_in_settings"


def upgrade() -> None:
    """The switch table."""
    op.create_table(
        TABLE,
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("credentials_sealed", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), server_default="1", nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", name=f"pk_{TABLE}"),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=f"fk_{TABLE}_tenant_id_tenants", ondelete="RESTRICT"
        ),
    )
    enable_tenant_rls(TABLE)
    grant_app(TABLE, ("SELECT", "INSERT", "UPDATE"))
    enable_actor_audit(TABLE)


def downgrade() -> None:
    """Drop it: a switch and dev-only credentials, no business data (a QA tenant re-enables)."""
    op.drop_table(TABLE)
