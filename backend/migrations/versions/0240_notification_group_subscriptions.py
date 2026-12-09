"""WP-056 S2c: a support group's own notification subscriptions (REQ-NTF-026).

A group can subscribe its members, or only its head, to group events ("new record in the group",
"record in the group updated"). These work on their own, with no separate global switch; only a
tenant rule that turns the event off stops them, and the group page says so (AC2).

- `notification_group_subscriptions`: one row per group, its choices as a map of event code to
  audience ("members" or "head"); an event not in the map is off. One version for the group, so
  a save names the one it read (rule g). A group removed later keeps its row, but the engine skips
  removed groups and the group-removed event clears the row (lane B's #842 notes).

Revision ID: 0240
Revises: 0239 (main's head at its queue turn)
Created: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

revision: str = "0240"
down_revision: str | None = "0239"  # main's head at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "notification_group_subscriptions"


def upgrade() -> None:
    """The table, tenant-first, with RLS."""
    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("group_id", sa.Uuid(), nullable=False),
        # Event code to audience, e.g. incident.created_in_group to members.
        sa.Column(
            "events",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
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
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f(f"fk_{TABLE}_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "group_id"],
            ["support_groups.tenant_id", "support_groups.id"],
            name=op.f(f"fk_{TABLE}_group"),
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint("jsonb_typeof(events) = 'object'", name=op.f(f"ck_{TABLE}_events_map")),
    )
    op.create_index(
        op.f(f"ix_{TABLE}_tenant_group_live"),
        TABLE,
        ["tenant_id", "group_id"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    enable_tenant_rls(TABLE)
    grant_app(TABLE, ("SELECT", "INSERT", "UPDATE"))  # cleared by soft delete, never removed
    enable_actor_audit(TABLE)


def downgrade() -> None:
    """Refuse while any tenant has a group subscription (rule 5h); else drop the table."""
    conn = op.get_bind()
    tenants = conn.execute(sa.text("SELECT audit_tenant_ids()")).scalars().all()
    for tenant in tenants:
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
        count = conn.execute(
            sa.text("SELECT count(*) FROM notification_group_subscriptions")
        ).scalar_one()
        if count:
            msg = f"0240 downgrade refused: tenant {tenant} has {count} group subscriptions"
            raise RuntimeError(msg)
    op.drop_table(TABLE)
