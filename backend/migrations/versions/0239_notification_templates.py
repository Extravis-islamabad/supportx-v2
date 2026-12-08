"""WP-056 S1: a tenant's own notification templates, their versions, and the shared layout.

REQ-NTF-011 and REQ-NTF-013. The shipped templates stay labels (one dictionary for
translators); a tenant's edit is a row here and wins over the label for that event and language.

- `notification_templates`: the live edit per (event, language): subject, body and in-app text,
  and the hash of the shipped default it was based on, so an upgrade that changes the default
  marks the edit "new default available" and never overwrites it (AC3). Reset soft-deletes it.
- `notification_template_versions`: every save, append only (the app role may only read and
  add), numbered per (event, language); a restore is a new version naming the one restored.
- `notification_layouts`: the shared header and footer per language (REQ-NTF-011 AC4).

Revision ID: 0239
Revises: 0226 (main's head when written; re-pointed at its queue turn)
Created: 2026-12-08
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

revision: str = "0239"
down_revision: str | None = "0226"  # main's head when written; re-pointed at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TEMPLATES = "notification_templates"
VERSIONS = "notification_template_versions"
LAYOUTS = "notification_layouts"
LANGUAGES = "language IN ('en', 'ar', 'ur')"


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


def _texts() -> list[sa.Column[Any]]:
    return [
        sa.Column("subject", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("in_app", sa.Text(), nullable=False),
        # SHA-256 (hex) of the shipped default the text was based on (REQ-NTF-013 AC3).
        sa.Column("default_hash", sa.String(length=64), nullable=False),
    ]


def _text_caps(table: str) -> list[sa.CheckConstraint]:
    return [
        sa.CheckConstraint(
            "char_length(subject) <= 1000 AND char_length(body) <= 20000"
            " AND char_length(in_app) <= 1000",
            name=op.f(f"ck_{table}_text_caps"),
        ),
        sa.CheckConstraint(LANGUAGES, name=op.f(f"ck_{table}_language_code")),
    ]


def _tenant_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["tenant_id"],
        ["tenants.id"],
        name=op.f(f"fk_{table}_tenant_id_tenants"),
        ondelete="RESTRICT",
    )


def upgrade() -> None:
    """The three tables, tenant-first, with RLS."""
    op.create_table(
        TEMPLATES,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("event_code", sa.String(length=100), nullable=False),
        sa.Column("language", sa.String(length=5), nullable=False),
        *_texts(),
        *_audit_columns(),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TEMPLATES}")),
        _tenant_fk(TEMPLATES),
        *_text_caps(TEMPLATES),
    )
    op.create_index(
        op.f(f"ix_{TEMPLATES}_tenant_event_language_live"),
        TEMPLATES,
        ["tenant_id", "event_code", "language"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    enable_tenant_rls(TEMPLATES)
    grant_app(TEMPLATES, ("SELECT", "INSERT", "UPDATE"))  # reset soft-deletes
    enable_actor_audit(TEMPLATES)

    op.create_table(
        VERSIONS,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("event_code", sa.String(length=100), nullable=False),
        sa.Column("language", sa.String(length=5), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        *_texts(),
        # A restore is a new version naming the one it restored (REQ-NTF-013 AC2).
        sa.Column("restored_from", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{VERSIONS}")),
        _tenant_fk(VERSIONS),
        *_text_caps(VERSIONS),
        sa.CheckConstraint("number >= 1", name=op.f(f"ck_{VERSIONS}_number_positive")),
        sa.UniqueConstraint(
            "tenant_id", "event_code", "language", "number", name=op.f(f"uq_{VERSIONS}_number")
        ),
    )
    enable_tenant_rls(VERSIONS)
    grant_app(VERSIONS, ("SELECT", "INSERT"))  # append only: history is never rewritten

    op.create_table(
        LAYOUTS,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("language", sa.String(length=5), nullable=False),
        sa.Column("header", sa.Text(), nullable=False, server_default=""),
        sa.Column("footer", sa.Text(), nullable=False, server_default=""),
        *_audit_columns(),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{LAYOUTS}")),
        _tenant_fk(LAYOUTS),
        sa.CheckConstraint(
            "char_length(header) <= 4000 AND char_length(footer) <= 4000",
            name=op.f(f"ck_{LAYOUTS}_text_caps"),
        ),
        sa.CheckConstraint(LANGUAGES, name=op.f(f"ck_{LAYOUTS}_language_code")),
    )
    op.create_index(
        op.f(f"ix_{LAYOUTS}_tenant_language_live"),
        LAYOUTS,
        ["tenant_id", "language"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    enable_tenant_rls(LAYOUTS)
    grant_app(LAYOUTS, ("SELECT", "INSERT", "UPDATE"))
    enable_actor_audit(LAYOUTS)


def downgrade() -> None:
    """Refuse while any tenant has its own template or layout (rule 5h); else drop the tables."""
    conn = op.get_bind()
    tenants = conn.execute(sa.text("SELECT audit_tenant_ids()")).scalars().all()
    for tenant in tenants:
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
        for table in (TEMPLATES, LAYOUTS):
            # nosemgrep: sx.sql-format - the table names are constants of this migration
            count = conn.execute(sa.text(f"SELECT count(*) FROM {table}")).scalar_one()  # noqa: S608 - a constant table name
            if count:
                msg = (
                    f"0239 downgrade refused: tenant {tenant} has {count} rows in {table} (rule 5h)"
                )
                raise RuntimeError(msg)
    for table in (LAYOUTS, VERSIONS, TEMPLATES):
        op.drop_table(table)
