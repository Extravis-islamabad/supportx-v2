"""WP-047b S4a: catalogue item versions (REQ-CAT-025; the coordinator's 12-14 shape).

Each publish of an item keeps a version; a request keeps the version it was raised on; edits to a
published item wait in a draft until they are published (AC3: "nothing changes until it is
published"). The item row stays the live, published item, so every requester path reads it as
before; only the admin's working copy is the row plus its draft.

- `catalog_items.draft`: pending field changes of a published item (the shapes `stored()` keeps),
  NULL when there are none. `catalog_items.published_version`: the live version's number.
- `catalog_item_versions`: one row per publish, the item's fields as field history keeps them
  (`snapshot()`), numbered per item from 1. Never edited (insert and read only).
- `work_items.catalog_item_version`: the version a service request was raised on (NULL on
  incidents and on requests raised before 0250, which fall back to the live item).
- Data step, per tenant with `app.tenant_id` set (business tables force RLS; see 0023): every
  published item gets version 1, a snapshot of it as it is now.

Revision ID: 0250
Revises: 0249 (main's head at its queue turn)
Created: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

revision: str = "0250"
down_revision: str | None = "0249"  # main's head at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "catalog_item_versions"

# The item's fields as `service_catalog.service.catalog.snapshot()` keeps them (IDs and times as
# text, money as text). Kept in step with ITEM_FIELDS by test_catalog_item_versions_migration.
SNAPSHOT_FIELDS = (
    "category_id",
    "names",
    "descriptions",
    "audience",
    "questions",
    "approval",
    "plan",
    "default_priority",
    "requester_sets_priority",
    "sla_policy_id",
    "group_id",
    "technician_id",
    "technician_after_approval",
    "count_approval_time",
    "auto_fulfil",
    "max_quantity",
    "asks_needed_by",
    "business_service_id",
    "request_limit",
    "request_limit_days",
    "over_limit",
    "kind",
    "template_id",
    "summaries",
    "keywords",
    "icon",
    "owner_id",
    "featured",
    "sort_order",
    "subject_template",
    "requesters_see_approval",
    "extra_category_ids",
    "price",
    "price_period",
    "internal_cost",
    "charge_to",
    "charge_question_key",
    "workflow_id",
    "form_sections",
    "form_rules",
    "publish_at",
    "retire_at",
    "status",
)
MONEY = frozenset({"price", "internal_cost"})


def _snapshot_sql() -> str:
    """`jsonb_build_object` of the item's fields, as `snapshot()` writes them."""
    parts = []
    for name in SNAPSHOT_FIELDS:
        value = f"ci.{name}::text" if name in MONEY else f"ci.{name}"
        parts.append(f"'{name}', {value}")
    # jsonb_build_object takes at most 100 arguments: two halves, merged.
    half = len(parts) // 2
    first = ", ".join(parts[:half])
    second = ", ".join(parts[half:])
    return f"jsonb_build_object({first}) || jsonb_build_object({second})"


def upgrade() -> None:
    """The draft and version columns, the versions table, and version 1 of published items."""
    op.add_column(
        "catalog_items",
        sa.Column("draft", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        if_not_exists=True,
    )
    op.add_column(
        "catalog_items",
        sa.Column("published_version", sa.Integer(), nullable=True),
        if_not_exists=True,
    )
    op.add_column(
        "work_items",
        sa.Column("catalog_item_version", sa.Integer(), nullable=True),
        if_not_exists=True,
    )
    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_by", sa.Uuid(), nullable=True),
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
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f(f"fk_{TABLE}_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        # Same tenant as its item: a foreign key ignores RLS, so it names the tenant too (lane B).
        sa.ForeignKeyConstraint(
            ["tenant_id", "item_id"],
            ["catalog_items.tenant_id", "catalog_items.id"],
            name=op.f(f"fk_{TABLE}_item"),
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint("number >= 1", name=op.f(f"ck_{TABLE}_number_positive")),
        sa.CheckConstraint(
            "jsonb_typeof(snapshot) = 'object'", name=op.f(f"ck_{TABLE}_snapshot_object")
        ),
    )
    op.create_index(
        op.f(f"ix_{TABLE}_tenant_item_number"),
        TABLE,
        ["tenant_id", "item_id", "number"],
        unique=True,
    )
    enable_tenant_rls(TABLE)
    grant_app(TABLE, ("SELECT", "INSERT"))  # a version is never edited or removed
    enable_actor_audit(TABLE)

    # Version 1 of every published item, per tenant (RLS is forced: app.tenant_id set, 0023).
    conn = op.get_bind()
    tenants = conn.execute(sa.text("SELECT audit_tenant_ids()")).scalars().all()
    for tenant in tenants:
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
        conn.execute(
            sa.text(
                # nosemgrep: sx.sql-format - TABLE and SNAPSHOT_FIELDS are this migration's constants
                f"""
                INSERT INTO {TABLE} (id, tenant_id, item_id, number, snapshot, published_at)
                SELECT gen_random_uuid(), ci.tenant_id, ci.id, 1, {_snapshot_sql()},  -- one-off copy (0023)
                       COALESCE(ci.published_at, now())
                FROM catalog_items ci
                WHERE ci.tenant_id = :t AND ci.status = 'published'
                  AND ci.published_version IS NULL
                  AND NOT EXISTS (
                      SELECT 1 FROM {TABLE} v WHERE v.tenant_id = ci.tenant_id
                        AND v.item_id = ci.id
                  )
                """  # noqa: S608 - the table name and the fixed field list, no input
            ),
            {"t": str(tenant)},
        )
        conn.execute(
            sa.text(
                """
                UPDATE catalog_items SET published_version = 1
                WHERE tenant_id = :t AND status = 'published' AND published_version IS NULL
                """
            ),
            {"t": str(tenant)},
        )


def downgrade() -> None:
    """Refuse while any item holds a draft or a second version (rule 5h); else drop it all.

    Version 1 rows only restate the live item, so they go with the table; a draft or a later
    version is someone's work and is never dropped silently.
    """
    conn = op.get_bind()
    tenants = conn.execute(sa.text("SELECT audit_tenant_ids()")).scalars().all()
    for tenant in tenants:
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
        drafts = conn.execute(
            sa.text(
                "SELECT count(*) FROM catalog_items WHERE tenant_id = :t AND draft IS NOT NULL"
            ),
            {"t": str(tenant)},
        ).scalar_one()
        later = conn.execute(
            # nosemgrep: sx.sql-format - TABLE is a constant table name in this migration
            sa.text(f"SELECT count(*) FROM {TABLE} WHERE tenant_id = :t AND number > 1"),  # noqa: S608 - fixed table name
            {"t": str(tenant)},
        ).scalar_one()
        if drafts or later:
            msg = (
                f"0250 downgrade refused: tenant {tenant} has {drafts} item drafts and "
                f"{later} later item versions"
            )
            raise RuntimeError(msg)
    op.drop_table(TABLE)
    op.drop_column("work_items", "catalog_item_version")
    op.drop_column("catalog_items", "published_version")
    op.drop_column("catalog_items", "draft")
