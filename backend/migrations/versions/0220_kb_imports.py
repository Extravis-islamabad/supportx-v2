"""Knowledge article imports (WP-060 S7; REQ-KB-088). Expand only, no data step.

- `kb_imports`: a CSV or Excel file of articles: mode, dry run, publish, the file (a stored file
  of the shared files service, never a column), progress, per-row outcomes and problems (codes
  only), the topics the run made. Tenant-scoped with RLS forced, actor audit, and no DELETE
  grant (history is kept, AC4).
- `file_links.owner_type` gains `kb_import` (the uploaded file, kept for the history until a
  finished import is 90 days old; then the file goes and `file_purged_at` says when).

The new permission `knowledge.import` needs no rows: built-in roles' grants are computed from
the module's PermissionSpec (knowledge_manager and the tenant admin); custom roles get it only
when an admin grants it.

The downgrade refuses while any tenant has an import or an import file, per tenant with
app.tenant_id set (rule 5h).

Revision ID: 0220
Revises: 0208
Created: 2026-12-02
"""

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

if TYPE_CHECKING:
    from datetime import datetime

revision: str = "0220"
down_revision: str | None = "0218"  # main's head now; re-pointed again at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "kb_imports"
# The same lists as app/modules/knowledge/domain/imports.py.
MODES = ("create", "create_update")
STATUSES = ("queued", "running", "checked", "done", "failed")
MAX_ROWS = 10_000
OWNER_TYPES_BEFORE = (
    "owner_type IN ('work_item', 'conversation_entry', 'draft', 'branding', 'kb_article',"
    " 'asset_disposal', 'asset')"
)
OWNER_TYPES_AFTER = (
    "owner_type IN ('work_item', 'conversation_entry', 'draft', 'branding', 'kb_article',"
    " 'asset_disposal', 'asset', 'kb_import')"
)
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


def _count(name: str) -> "sa.Column[int]":
    return sa.Column(name, sa.Integer(), server_default="0", nullable=False)


def upgrade() -> None:
    """Adds kb_imports and the kb_import file owner."""
    op.create_table(
        TABLE,
        *_entity(),
        sa.Column("mode", sa.String(20), nullable=False),
        sa.Column("dry_run", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("publish", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("file_format", sa.String(10), nullable=False),
        sa.Column("file_id", sa.Uuid(), nullable=True),
        sa.Column("file_purged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(20), server_default="queued", nullable=False),
        _count("total"),
        _count("processed"),
        _count("created_count"),
        _count("updated_count"),
        _count("failed_count"),
        _count("topics_planned"),
        sa.Column(
            "topics_created",
            postgresql.ARRAY(sa.Uuid()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column("problems", _JSON, server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("results", _JSON, server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("failure", sa.String(50), nullable=True),
        sa.Column("failure_detail", sa.String(100), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(_in("mode", MODES), name=op.f(f"ck_{TABLE}_mode")),
        sa.CheckConstraint(_in("status", STATUSES), name=op.f(f"ck_{TABLE}_status")),
        sa.CheckConstraint(_in("file_format", ("csv", "xlsx")), name=op.f(f"ck_{TABLE}_format")),
        sa.CheckConstraint(f"total BETWEEN 0 AND {MAX_ROWS}", name=op.f(f"ck_{TABLE}_total")),
        sa.CheckConstraint("processed BETWEEN 0 AND total", name=op.f(f"ck_{TABLE}_processed")),
        sa.CheckConstraint("jsonb_typeof(problems) = 'array'", name=op.f(f"ck_{TABLE}_problems")),
        sa.CheckConstraint("jsonb_typeof(results) = 'array'", name=op.f(f"ck_{TABLE}_results")),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f(f"fk_{TABLE}_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
    )
    op.create_index("ix_kb_imports_tenant_created", TABLE, ["tenant_id", "created_at", "id"])
    op.create_index(
        "ix_kb_imports_pending",
        TABLE,
        ["tenant_id", "created_at"],
        postgresql_where=sa.text("status IN ('queued', 'running') AND deleted_at IS NULL"),
    )
    enable_tenant_rls(TABLE)
    grant_app(TABLE, ("SELECT", "INSERT", "UPDATE"))  # history is kept: no DELETE
    enable_actor_audit(TABLE)
    op.drop_constraint(op.f("ck_file_links_owner_type"), "file_links", type_="check")
    op.create_check_constraint(op.f("ck_file_links_owner_type"), "file_links", OWNER_TYPES_AFTER)


# Each tenant's rows are visible only with its app.tenant_id set (RLS FORCE).
_REFUSE_IF_ANY = """
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM kb_imports)
           OR EXISTS (SELECT 1 FROM file_links WHERE owner_type = 'kb_import') THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has knowledge imports (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""


def downgrade() -> None:
    """Drops what 0220 added only while no tenant uses it; otherwise refuses."""
    op.execute(_REFUSE_IF_ANY)
    op.drop_constraint(op.f("ck_file_links_owner_type"), "file_links", type_="check")
    op.create_check_constraint(op.f("ck_file_links_owner_type"), "file_links", OWNER_TYPES_BEFORE)
    op.drop_table(TABLE)
