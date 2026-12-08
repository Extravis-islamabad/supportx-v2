"""Preview the portal as a person (REQ-PRT-032, D-143; lane B's 8 conditions), 0226.

An admin with `users.preview` previews what a person is offered in the portal, read-only, for a
limited time. This adds:

- `user_previews` (tenant-first, RLS): the admin, the person, when it started and ends, how it
  ended, the one-time handoff (only its SHA-256, 60 seconds) that carries it from the console to
  the admin's own portal session, that session (only its SHA-256), and the route templates and
  file ids seen (capped at 500, never query strings; condition 8).
- two identity settings: `preview_minutes` (15 by default, 5 to 30) and `preview_notice` ("An
  admin previewed your view" in the person's security activity; on by default).

The app role may insert and update previews, never delete them (the record is the audit's).
One live preview per admin. The downgrade refuses while any tenant has a preview (rule 5h).

Revision ID: 0226
Revises: 0231 (main's head at its queue turn; written on 0224)
Created: 2026-12-04
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

revision: str = "0226"
down_revision: str | None = "0231"  # main's head at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PREVIEWS = "user_previews"
END_REASONS = ("ended", "expired", "signed_out", "refused_later", "replaced")


def _codes(column: str, codes: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{c}'" for c in codes) + ")"


def _audit_columns() -> list[sa.Column[Any]]:
    return [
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
    ]


def upgrade() -> None:
    """The previews table and the two settings."""
    op.add_column(
        "identity_settings",
        sa.Column("preview_minutes", sa.Integer(), server_default="15", nullable=False),
    )
    op.add_column(
        "identity_settings",
        sa.Column("preview_notice", sa.Boolean(), server_default="true", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_identity_settings_preview_minutes_range"),
        "identity_settings",
        "preview_minutes BETWEEN 5 AND 30",
    )
    op.create_table(
        PREVIEWS,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("admin_id", sa.Uuid(), nullable=False),
        sa.Column("person_id", sa.Uuid(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("end_reason", sa.String(length=20), nullable=True),
        # The one-time handoff (condition 1): only its SHA-256, burnt when claimed.
        sa.Column("handoff_hash", sa.LargeBinary(length=32), nullable=True),
        sa.Column("handoff_expires_at", sa.DateTime(timezone=True), nullable=True),
        # The admin's portal session it is bound to: only its SHA-256.
        sa.Column("session_hash", sa.LargeBinary(length=32), nullable=True),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "routes_seen",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        *_audit_columns(),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{PREVIEWS}")),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f(f"fk_{PREVIEWS}_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "admin_id"],
            ["users.tenant_id", "users.id"],
            name=op.f(f"fk_{PREVIEWS}_admin"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "person_id"],
            ["users.tenant_id", "users.id"],
            name=op.f(f"fk_{PREVIEWS}_person"),
        ),
        sa.CheckConstraint(
            "end_reason IS NULL OR " + _codes("end_reason", END_REASONS),
            name=op.f(f"ck_{PREVIEWS}_end_reason_code"),
        ),
        sa.CheckConstraint(
            "(ended_at IS NULL) = (end_reason IS NULL)", name=op.f(f"ck_{PREVIEWS}_ended_whole")
        ),
        sa.CheckConstraint(
            "ends_at > started_at AND ends_at <= started_at + interval '30 minutes'",
            name=op.f(f"ck_{PREVIEWS}_window"),
        ),
        sa.CheckConstraint("admin_id <> person_id", name=op.f(f"ck_{PREVIEWS}_not_oneself")),
        sa.CheckConstraint(
            "jsonb_typeof(routes_seen) = 'array' AND jsonb_array_length(routes_seen) <= 500",
            name=op.f(f"ck_{PREVIEWS}_routes_seen_cap"),
        ),
    )
    # One live preview per admin (lane B: fine as planned).
    op.create_index(
        op.f(f"ix_{PREVIEWS}_tenant_admin_live"),
        PREVIEWS,
        ["tenant_id", "admin_id"],
        unique=True,
        postgresql_where=sa.text("ended_at IS NULL"),
    )
    op.create_index(
        op.f(f"ix_{PREVIEWS}_tenant_handoff_hash"),
        PREVIEWS,
        ["tenant_id", "handoff_hash"],
        unique=True,
        postgresql_where=sa.text("handoff_hash IS NOT NULL"),
    )
    op.create_index(op.f(f"ix_{PREVIEWS}_tenant_person"), PREVIEWS, ["tenant_id", "person_id"])
    enable_tenant_rls(PREVIEWS)
    grant_app(PREVIEWS, ("SELECT", "INSERT", "UPDATE"))  # never deleted: the audit's record
    enable_actor_audit(PREVIEWS)


def downgrade() -> None:
    """Refuse while any tenant has a preview (rule 5h); else drop it all."""
    conn = op.get_bind()
    tenants = conn.execute(sa.text("SELECT audit_tenant_ids()")).scalars().all()
    for tenant in tenants:
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
        # nosemgrep: sx.sql-format - PREVIEWS is a constant table name in this migration
        count = conn.execute(sa.text(f"SELECT count(*) FROM {PREVIEWS}")).scalar_one()  # noqa: S608 - a constant table name
        if count:
            msg = f"0226 downgrade refused: tenant {tenant} has {count} previews (rule 5h)"
            raise RuntimeError(msg)
    conn.execute(sa.text("SELECT set_config('app.tenant_id', '', true)"))
    op.drop_table(PREVIEWS)
    op.drop_constraint(
        op.f("ck_identity_settings_preview_minutes_range"), "identity_settings", type_="check"
    )
    op.drop_column("identity_settings", "preview_notice")
    op.drop_column("identity_settings", "preview_minutes")
