"""The shared import core (ADR-061; REQ-ADM-085..088): runs and their kept rows.

- `import_runs`: one import (an upload, or a discovery source's run): its target, trigger,
  source, actor and scope, mode and match key, mapping, dry run, status, counts, the resume mark,
  the uploaded file (a stored file of the files service, owner `import_run`), and failure.
  At most one active run per source (a partial unique index).
- `import_rows`: the rows a person may need to see again (failed, skipped, in review), with
  their problems (codes only, never cell text), a review payload and the decision on it.
- `file_links.owner_type` gains `import_run`.

Expand only; RLS forced on both tables; the downgrade refuses while any tenant has a run.

Revision ID: 0269
Revises: 0281 (main's head at its queue turn, 12-22)
"""

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

if TYPE_CHECKING:
    from datetime import datetime

revision: str = "0269"
down_revision: str | None = "0281"  # main's head at its queue turn (12-22)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RUNS = "import_runs"
ROWS = "import_rows"
TRIGGERS = ("manual", "scheduled")
ACTOR_TYPES = ("user", "system")
MODES = ("add", "update", "add_update")
STATUSES = ("queued", "reading", "checked", "running", "done", "failed", "cancelled")
ACTIVE = ("queued", "reading", "running")
OUTCOMES = ("created", "updated", "unchanged", "skipped", "failed", "needs_review")
STATES = ("open", "accepted", "merged", "rejected", "expired")
DECISIONS = ("accept", "merge", "reject")
COUNTS = (
    "processed",
    "created_count",
    "updated_count",
    "unchanged_count",
    "skipped_count",
    "failed_count",
    "needs_review_count",
    "awaiting_review_count",
)
# The check as its parent left it: 0279 (licence documents, before 0269 in the chain since the
# re-point at its queue turn) added 'software_licence' (lane B's review, 12-22). Both lists keep it,
# so neither the upgrade nor the downgrade refuses a licence's documents.
OWNER_TYPES_BEFORE = (
    "owner_type IN ('work_item', 'conversation_entry', 'draft', 'branding', 'kb_article',"
    " 'asset_disposal', 'asset', 'kb_import', 'software_licence')"
)
OWNER_TYPES_AFTER = (
    "owner_type IN ('work_item', 'conversation_entry', 'draft', 'branding', 'kb_article',"
    " 'asset_disposal', 'asset', 'kb_import', 'software_licence', 'import_run')"
)
# An import's upload is kept as a file with source `import` (system/service/imports.FILE_SOURCE);
# 0156's list didn't have it, so every upload broke this check (found 12-21 when B1/B2 first ran
# against real storage).
FILE_SOURCES_BEFORE = "source IN ('ui', 'api', 'email', 'portal', 'knowledge', 'copy')"
FILE_SOURCES_AFTER = "source IN ('ui', 'api', 'email', 'portal', 'knowledge', 'copy', 'import')"
_JSON = postgresql.JSONB(astext_type=sa.Text())


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _timestamp(name: str) -> "sa.Column[datetime]":
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def _entity() -> list["sa.Column[Any]"]:  # Any: uuid, time and integer columns together
    return [
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), server_default="1", nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    ]


def _tenant_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["tenant_id"],
        ["tenants.id"],
        name=op.f(f"fk_{table}_tenant_id_tenants"),
        ondelete="RESTRICT",
    )


def upgrade() -> None:
    """The two tables, their indexes and RLS, and the files owner type."""
    op.create_table(
        RUNS,
        *_entity(),
        sa.Column("target", sa.String(60), nullable=False),
        sa.Column("trigger", sa.String(20), server_default="manual", nullable=False),
        sa.Column("source_kind", sa.String(30), server_default="upload", nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=True),
        sa.Column("actor_type", sa.String(10), server_default="user", nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("scope", _JSON, server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("mode", sa.String(20), nullable=False),
        sa.Column("match_key", sa.String(60), nullable=True),
        sa.Column("mapping", _JSON, nullable=True),
        sa.Column("header", _JSON, nullable=True),
        sa.Column("dry_run", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("status", sa.String(20), server_default="queued", nullable=False),
        sa.Column("total", sa.Integer(), nullable=True),
        *(sa.Column(name, sa.Integer(), server_default="0", nullable=False) for name in COUNTS),
        sa.Column("resume_after", sa.Integer(), nullable=True),
        sa.Column("cancel_requested", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("file_id", sa.Uuid(), nullable=True),
        sa.Column("file_name", sa.String(255), nullable=True),
        sa.Column("file_deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failure", sa.String(50), nullable=True),
        sa.Column("failure_row", sa.Integer(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(_in("trigger", TRIGGERS), name=op.f(f"ck_{RUNS}_trigger")),
        sa.CheckConstraint(_in("actor_type", ACTOR_TYPES), name=op.f(f"ck_{RUNS}_actor_type")),
        sa.CheckConstraint(_in("mode", MODES), name=op.f(f"ck_{RUNS}_mode")),
        sa.CheckConstraint(_in("status", STATUSES), name=op.f(f"ck_{RUNS}_status")),
        sa.CheckConstraint("jsonb_typeof(scope) = 'object'", name=op.f(f"ck_{RUNS}_scope")),
        # Only the scheduler (a system actor) sets a source or a scope (lane B's B4).
        sa.CheckConstraint(
            "actor_type = 'system' OR (source_id IS NULL AND scope = '{}'::jsonb)",
            name=op.f(f"ck_{RUNS}_person_has_no_source"),
        ),
        _tenant_fk(RUNS),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{RUNS}")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f(f"uq_{RUNS}_tenant_id_id")),
    )
    op.create_index("ix_import_runs_tenant_created", RUNS, ["tenant_id", "created_at", "id"])
    op.create_index("ix_import_runs_actor", RUNS, ["tenant_id", "actor_id", "created_at"])
    op.create_index(
        "ix_import_runs_active",
        RUNS,
        ["tenant_id", "created_at"],
        postgresql_where=sa.text(_in("status", ACTIVE) + " AND deleted_at IS NULL"),
    )
    # One active run per source (lane A's point 4): a second is refused by the database too.
    op.create_index(
        "uq_import_runs_one_active_per_source",
        RUNS,
        ["tenant_id", "source_id"],
        unique=True,
        # nosemgrep: sx.sql-format - _in() quotes the fixed ACTIVE status codes from this module
        postgresql_where=sa.text(
            "source_id IS NOT NULL AND " + _in("status", ACTIVE) + " AND deleted_at IS NULL"
        ),
    )
    op.create_table(
        ROWS,
        *_entity(),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("row_number", sa.Integer(), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("state", sa.String(20), nullable=True),
        sa.Column("record_id", sa.Uuid(), nullable=True),
        sa.Column("problems", _JSON, server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("review", _JSON, nullable=True),
        sa.Column("sources", _JSON, server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("decision", sa.String(20), nullable=True),
        sa.Column("merged_into", sa.Uuid(), nullable=True),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(_in("outcome", OUTCOMES), name=op.f(f"ck_{ROWS}_outcome")),
        sa.CheckConstraint(
            f"state IS NULL OR {_in('state', STATES)}", name=op.f(f"ck_{ROWS}_state")
        ),
        sa.CheckConstraint(
            f"decision IS NULL OR {_in('decision', DECISIONS)}", name=op.f(f"ck_{ROWS}_decision")
        ),
        sa.CheckConstraint("jsonb_typeof(problems) = 'array'", name=op.f(f"ck_{ROWS}_problems")),
        sa.CheckConstraint("row_number >= 0", name=op.f(f"ck_{ROWS}_row_number")),
        _tenant_fk(ROWS),
        # Same tenant as its run, always (rule 5a).
        sa.ForeignKeyConstraint(
            ["tenant_id", "run_id"],
            [f"{RUNS}.tenant_id", f"{RUNS}.id"],
            name=op.f(f"fk_{ROWS}_run"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{ROWS}")),
    )
    op.create_index("ix_import_rows_run", ROWS, ["tenant_id", "run_id", "row_number"])
    op.create_index("ix_import_rows_record", ROWS, ["tenant_id", "record_id"])
    op.create_index(
        "ix_import_rows_open",
        ROWS,
        ["tenant_id", "created_at"],
        postgresql_where=sa.text("state = 'open'"),
    )
    for table in (RUNS, ROWS):
        enable_tenant_rls(table)
        enable_actor_audit(table)
    # Runs and rows are purged after their retention (B6), so the app may delete them.
    grant_app(RUNS, ("SELECT", "INSERT", "UPDATE", "DELETE"))
    grant_app(ROWS, ("SELECT", "INSERT", "UPDATE", "DELETE"))
    op.drop_constraint(op.f("ck_file_links_owner_type"), "file_links", type_="check")
    op.create_check_constraint(op.f("ck_file_links_owner_type"), "file_links", OWNER_TYPES_AFTER)
    op.drop_constraint(op.f("ck_files_source"), "files", type_="check")
    op.create_check_constraint(op.f("ck_files_source"), "files", FILE_SOURCES_AFTER)


# Each tenant's rows are visible only with its app.tenant_id set (RLS FORCE).
_REFUSE_IF_ANY = """
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM import_runs)
           OR EXISTS (SELECT 1 FROM file_links WHERE owner_type = 'import_run')
           OR EXISTS (SELECT 1 FROM files WHERE source = 'import') THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has imports (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""


def downgrade() -> None:
    """Drops what 0269 added only while no tenant has an import; otherwise refuses."""
    op.execute(_REFUSE_IF_ANY)
    op.drop_constraint(op.f("ck_files_source"), "files", type_="check")
    op.create_check_constraint(op.f("ck_files_source"), "files", FILE_SOURCES_BEFORE)
    op.drop_constraint(op.f("ck_file_links_owner_type"), "file_links", type_="check")
    op.create_check_constraint(op.f("ck_file_links_owner_type"), "file_links", OWNER_TYPES_BEFORE)
    op.drop_table(ROWS)
    op.drop_table(RUNS)
