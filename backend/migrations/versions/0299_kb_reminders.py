"""Knowledge advance reminders (WP-060 S4, lane B; REQ-KB-036), 0299 (PLACEHOLDER number).

**The number is a placeholder:** the real revision comes from the coordinator at its queue turn,
when this file is renamed and `revision` / `down_revision` re-pointed onto main's head then.

Expand only, no data step:

- `kb_reminders` (RLS): one row per article, kind (`review_soon`, `expiry_soon`) and date
  reminded of (`for_date`), with the day it went (`sent_on`). The unique key
  `(tenant_id, article_id, kind, for_date)` makes each date remind once, even when two sweeps
  race. Bookkeeping only: the article itself, and its `version`, are never touched. The
  application role may read and add rows, never change or delete them.

The on-the-day reminder keeps its own column (`kb_articles.review_reminded_on`, unchanged).
The downgrade stops while any tenant has a reminder row (rule 5h), then drops the table.

Revision ID: 0299
Revises: 0208
Created: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

revision: str = "0299"  # PLACEHOLDER: the coordinator gives the real number
# main's head when written; re-pointed onto main's head at its queue turn.
down_revision: str | None = "0208"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "kb_reminders"

# Business tables force RLS: the check runs once per tenant (D-113).
GUARD = f"""
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM {TABLE}) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has knowledge reminders (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""  # noqa: S608 - a fixed table name, no input


def upgrade() -> None:
    """The reminder table, its two indexes, the kind check, RLS and the app role's grants."""
    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("article_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("for_date", sa.Date(), nullable=False),
        sa.Column("sent_on", sa.Date(), nullable=False),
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
        sa.CheckConstraint(
            "kind IN ('review_soon', 'expiry_soon')", name=op.f("ck_kb_reminders_kind_code")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f(f"fk_{TABLE}_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "article_id"],
            ["kb_articles.tenant_id", "kb_articles.id"],
            name="fk_kb_reminders_article",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
    )
    op.create_index(
        "uq_kb_reminders_article_kind_date",
        TABLE,
        ["tenant_id", "article_id", "kind", "for_date"],
        unique=True,
    )
    op.create_index("ix_kb_reminders_tenant_sent_on", TABLE, ["tenant_id", "sent_on"])
    enable_tenant_rls(TABLE)
    enable_actor_audit(TABLE)
    grant_app(TABLE, ("SELECT", "INSERT"))


def downgrade() -> None:
    """Back to before (stops while any tenant has a reminder row)."""
    op.execute(GUARD)
    op.drop_index("ix_kb_reminders_tenant_sent_on", table_name=TABLE)
    op.drop_index("uq_kb_reminders_article_kind_date", table_name=TABLE)
    op.drop_table(TABLE)
