"""Import sources (WP-065 I1; ADR-059 on ADR-061; DSC-013, D-233), 0283.

`import_sources`: where a discovery import's rows come from (a connector), where they go (a
target registered with the shared import core), how they are matched and mapped, how often it
runs, and the service identity its runs act as. Runs are the core's `import_runs` (0269), linked
by their opaque `source_id`: no second run table. The credential is never a column here: it sits
in the integrations secret store (owner kind `import_source`), referenced by `credential_ref`.

Tenant-scoped with RLS forced, through migrations/helpers.py only; every index starts with
tenant_id. Expand only, no data step. The downgrade refuses while any tenant has a source (5h).

Revision ID: 0283
Revises: 0269 (#988, built on it; re-pointed onto main's head at its queue turn)
Created: 2026-12-21
"""

from collections.abc import Sequence
from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

if TYPE_CHECKING:
    from datetime import datetime

revision: str = "0283"
down_revision: str | None = "0269"  # built on #988; re-pointed onto main's head at its turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SOURCES = "import_sources"
CONNECTORS = ("file_drop", "rest")
MODES = ("add", "update", "add_update")
_JSON = postgresql.JSONB(astext_type=sa.Text())


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _timestamp(name: str) -> "sa.Column[datetime]":
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    """The sources table, its indexes and RLS."""
    op.create_table(
        SOURCES,
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), server_default="1", nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("connector", sa.String(30), nullable=False),
        sa.Column("target", sa.String(60), nullable=False),
        sa.Column("mode", sa.String(20), server_default="add_update", nullable=False),
        sa.Column("match_key", sa.String(60), nullable=True),
        sa.Column("mapping", _JSON, server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("scope", _JSON, server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("settings", _JSON, server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("schedule_minutes", sa.Integer(), nullable=True),
        sa.Column("enabled", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("service_identity_id", sa.Uuid(), nullable=False),
        sa.Column("credential_ref", sa.Uuid(), nullable=True),
        sa.CheckConstraint(_in("connector", CONNECTORS), name=op.f(f"ck_{SOURCES}_connector")),
        sa.CheckConstraint(_in("mode", MODES), name=op.f(f"ck_{SOURCES}_mode")),
        sa.CheckConstraint(
            "schedule_minutes IS NULL OR schedule_minutes BETWEEN 60 AND 10080",
            name=op.f(f"ck_{SOURCES}_schedule"),
        ),
        sa.CheckConstraint("jsonb_typeof(mapping) = 'array'", name=op.f(f"ck_{SOURCES}_mapping")),
        sa.CheckConstraint("jsonb_typeof(scope) = 'object'", name=op.f(f"ck_{SOURCES}_scope")),
        sa.CheckConstraint(
            "jsonb_typeof(settings) = 'object'", name=op.f(f"ck_{SOURCES}_settings")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f(f"fk_{SOURCES}_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{SOURCES}")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f(f"uq_{SOURCES}_tenant_id_id")),
    )
    op.create_index(
        "uq_import_sources_name",
        SOURCES,
        ["tenant_id", sa.text("lower(name)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_import_sources_due",
        SOURCES,
        ["tenant_id", "next_run_at"],
        postgresql_where=sa.text("enabled AND deleted_at IS NULL AND next_run_at IS NOT NULL"),
    )
    enable_tenant_rls(SOURCES)
    enable_actor_audit(SOURCES)
    grant_app(SOURCES, ("SELECT", "INSERT", "UPDATE"))  # soft delete only (rule 6)


_REFUSE_IF_ANY = f"""
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM {SOURCES}) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has import sources (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""  # noqa: S608 - a fixed table name, no input


def downgrade() -> None:
    """Drops the table only while no tenant has a source."""
    op.execute(_REFUSE_IF_ANY)
    op.drop_table(SOURCES)
