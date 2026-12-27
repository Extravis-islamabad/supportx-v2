"""Folder pickup's files (D-248; WP-065; ADR-059 "Folder pickup"), 0292.

`import_pickup_files`: every file a folder source looked at closely enough to read, by name, size,
mtime and checksum, with what became of it (imported, a duplicate of an earlier file, or refused
with a code) and whether it was moved into the folder's archive. It is what keeps a file from
being imported twice when the folder is read-only and files stay where they are (D-248: dedupe by
name and checksum; the checksum decides): one live row per (source, checksum), claimed in the
transaction that starts the run.

`import_sources.connector` gains `folder`. The CHECK is rewritten from 0283's list, the only
migration that set it (checked against main's live schema at 0291, its parent).

Tenant-scoped with RLS forced, through migrations/helpers.py only; every index starts with
tenant_id. Rows are never deleted by the app (SELECT, INSERT, UPDATE only). Expand only, no data
step. The downgrade refuses while any tenant has a folder source or a pickup row (rule 5h).

Revision ID: 0292
Revises: 0291 (main's head at this migration's queue turn: lane B's D-250, #1103)
Created: 2026-12-26
"""

from collections.abc import Sequence
from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

if TYPE_CHECKING:
    from datetime import datetime

revision: str = "0292"
down_revision: str | None = "0291"  # main's head at its queue turn (D-250, #1103)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FILES = "import_pickup_files"
SOURCES = "import_sources"
CONNECTORS_BEFORE = ("file_drop", "rest")
CONNECTORS = (*CONNECTORS_BEFORE, "folder")
OUTCOMES = ("claimed", "imported", "failed", "checked", "duplicate", "refused")
# Outcomes that never hold a checksum's claim: a duplicate points at the file that does, a dry
# run's file ("checked") stays importable, a refused file may have none (never read whole).
UNCLAIMED = ("duplicate", "checked", "refused")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _timestamp(name: str) -> "sa.Column[datetime]":
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def _connectors(values: tuple[str, ...]) -> None:
    name = op.f(f"ck_{SOURCES}_connector")
    op.drop_constraint(name, SOURCES, type_="check")
    op.create_check_constraint(name, SOURCES, _in("connector", values))


def upgrade() -> None:
    """The folder connector, the files table, its indexes and RLS."""
    _connectors(CONNECTORS)
    op.create_table(
        FILES,
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), server_default="1", nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("mtime", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=True),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("code", sa.String(80), nullable=True),
        sa.Column("duplicate_of", sa.Uuid(), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(_in("outcome", OUTCOMES), name=op.f(f"ck_{FILES}_outcome")),
        sa.CheckConstraint("size >= 0", name=op.f(f"ck_{FILES}_size")),
        sa.CheckConstraint(
            "sha256 ~ '^[0-9a-f]{64}$' OR (sha256 IS NULL AND outcome = 'refused')",
            name=op.f(f"ck_{FILES}_sha256"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f(f"fk_{FILES}_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "source_id"],
            [f"{SOURCES}.tenant_id", f"{SOURCES}.id"],
            name=op.f(f"fk_{FILES}_tenant_id_source_id_{SOURCES}"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "run_id"],
            ["import_runs.tenant_id", "import_runs.id"],
            name=op.f(f"fk_{FILES}_tenant_id_run_id_import_runs"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{FILES}")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f(f"uq_{FILES}_tenant_id_id")),
    )
    # One live row per content: the claim. Duplicates, dry runs' files and refused files are
    # recorded (so the next run skips an unchanged one without reading) but never claim it.
    op.create_index(
        "uq_import_pickup_files_content",
        FILES,
        ["tenant_id", "source_id", "sha256"],
        unique=True,
        # nosemgrep: sx.sql-format - _in() quotes the fixed UNCLAIMED outcome codes from this module
        postgresql_where=sa.text(f"NOT ({_in('outcome', UNCLAIMED)})"),
    )
    # A file seen before, unchanged (name, size, mtime), is skipped without being read again.
    op.create_index(
        "ix_import_pickup_files_seen", FILES, ["tenant_id", "source_id", "name", "size", "mtime"]
    )
    # The per-day cap and the history.
    op.create_index(
        "ix_import_pickup_files_recent", FILES, ["tenant_id", "source_id", "created_at"]
    )
    op.create_index("ix_import_pickup_files_run", FILES, ["tenant_id", "run_id"])
    enable_tenant_rls(FILES)
    enable_actor_audit(FILES)
    grant_app(FILES, ("SELECT", "INSERT", "UPDATE"))  # never deleted by the app (rule 6)


_REFUSE_IF_ANY = f"""
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM {FILES})
           OR EXISTS (SELECT 1 FROM {SOURCES} WHERE connector = 'folder') THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has folder pickups (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""  # noqa: S608 - fixed table names, no input


def downgrade() -> None:
    """Drops the table and the connector only while no tenant uses them."""
    op.execute(_REFUSE_IF_ANY)
    op.drop_table(FILES)
    _connectors(CONNECTORS_BEFORE)
