"""WP-047b S4b-1: orders and bundles (REQ-SR-013, REQ-CAT-023; the coordinator's 12-15 plan).

One submission of several catalogue items (a cart, or a bundle's chosen items) is an order: a
parent record with one service request per item. Each request keeps its own form, approvals,
SLA and fulfilment; the order only groups them and closes when the last of them ends.

- `service_request_orders`: the order (ORD-n from the per-tenant counter), who it was for and who
  sent it, the way it came in, whether it came from a cart or a bundle, and its status (open,
  closed: derived from its requests by the order-close consumer, never set by a client).
- `work_items.order_id`: the order a service request belongs to (NULL for a request raised on its
  own). A foreign key ignores RLS, so it names the tenant too (lane B, as 0250).
- `catalog_items.kind` takes `bundle`; `catalog_items.components` holds a bundle's items
  (`[{item_id, optional, position}]`, NULL on every other item). The rules (2 to 20 service
  items, no nesting, no duplicates, no clashing questions) are the service's, checked on save.

No data step: nothing existing becomes an order or a bundle.

Revision ID: 0251
Revises: 0244 (main's head now; re-pointed at its queue turn)
Created: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

revision: str = "0251"
down_revision: str | None = (
    "0244"  # main's head now (0244 on 0250); re-pointed again at its queue turn
)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "service_request_orders"
KINDS_BEFORE = "kind IN ('service', 'incident_template')"
KINDS_AFTER = "kind IN ('service', 'incident_template', 'bundle')"


def upgrade() -> None:
    """The orders table, `work_items.order_id`, and the bundle kind and components."""
    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("display_id", sa.String(length=20), nullable=False),
        sa.Column("requester_id", sa.Uuid(), nullable=False),
        sa.Column("submitted_by", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(length=20), nullable=False),
        sa.Column("source", sa.String(length=10), nullable=False),
        sa.Column("bundle_item_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=10), server_default="open", nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("version", sa.BigInteger(), server_default="1", nullable=False),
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
        # Same tenant as the people and the bundle: a foreign key ignores RLS (lane B, as 0250).
        sa.ForeignKeyConstraint(
            ["tenant_id", "requester_id"],
            ["users.tenant_id", "users.id"],
            name=op.f(f"fk_{TABLE}_requester"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "submitted_by"],
            ["users.tenant_id", "users.id"],
            name=op.f(f"fk_{TABLE}_submitted_by"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "bundle_item_id"],
            ["catalog_items.tenant_id", "catalog_items.id"],
            name=op.f(f"fk_{TABLE}_bundle_item"),
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint("source IN ('cart', 'bundle')", name=op.f(f"ck_{TABLE}_source_code")),
        sa.CheckConstraint(
            "(source = 'bundle') = (bundle_item_id IS NOT NULL)",
            name=op.f(f"ck_{TABLE}_bundle_named"),
        ),
        sa.CheckConstraint("status IN ('open', 'closed')", name=op.f(f"ck_{TABLE}_status_code")),
        sa.CheckConstraint(
            "(status = 'closed') = (closed_at IS NOT NULL)",
            name=op.f(f"ck_{TABLE}_closed_at_set"),
        ),
        sa.CheckConstraint(
            "channel IN ('portal', 'console', 'api')", name=op.f(f"ck_{TABLE}_channel_code")
        ),
        sa.CheckConstraint("version >= 1", name=op.f(f"ck_{TABLE}_version_positive")),
    )
    # The target of work_items' same-tenant foreign key, and the ORD-n lookup.
    op.create_index(op.f(f"ix_{TABLE}_tenant_id_id"), TABLE, ["tenant_id", "id"], unique=True)
    op.create_index(
        op.f(f"ix_{TABLE}_tenant_display_id"), TABLE, ["tenant_id", "display_id"], unique=True
    )
    op.create_index(
        op.f(f"ix_{TABLE}_tenant_requester"), TABLE, ["tenant_id", "requester_id", "created_at"]
    )
    enable_tenant_rls(TABLE)
    grant_app(TABLE, ("SELECT", "INSERT", "UPDATE"))  # an order is never deleted
    enable_actor_audit(TABLE)

    op.add_column("work_items", sa.Column("order_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_work_items_order"),
        "work_items",
        TABLE,
        ["tenant_id", "order_id"],
        ["tenant_id", "id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        op.f("ix_work_items_tenant_order"),
        "work_items",
        ["tenant_id", "order_id"],
        postgresql_where=sa.text("order_id IS NOT NULL"),
    )

    op.add_column(
        "catalog_items",
        sa.Column("components", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.drop_constraint(op.f("ck_catalog_items_kind_code"), "catalog_items", type_="check")
    op.create_check_constraint(op.f("ck_catalog_items_kind_code"), "catalog_items", KINDS_AFTER)
    op.create_check_constraint(
        op.f("ck_catalog_items_components_bundle_only"),
        "catalog_items",
        "(kind = 'bundle') = (components IS NOT NULL)"
        " AND (components IS NULL OR jsonb_typeof(components) = 'array')",
    )


def downgrade() -> None:
    """Refuse while any order or bundle exists (rule 5h); else drop it all.

    An order groups people's requests and a bundle is an admin's work: neither is dropped
    silently. Without them, the tables and columns hold nothing.
    """
    conn = op.get_bind()
    tenants = conn.execute(sa.text("SELECT audit_tenant_ids()")).scalars().all()
    for tenant in tenants:
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
        orders = conn.execute(
            sa.text(f"SELECT count(*) FROM {TABLE} WHERE tenant_id = :t"),  # noqa: S608 - fixed table name
            {"t": str(tenant)},
        ).scalar_one()
        bundles = conn.execute(
            sa.text("SELECT count(*) FROM catalog_items WHERE tenant_id = :t AND kind = 'bundle'"),
            {"t": str(tenant)},
        ).scalar_one()
        if orders or bundles:
            msg = (
                f"0251 downgrade refused: tenant {tenant} has {orders} orders and {bundles} bundles"
            )
            raise RuntimeError(msg)
    op.drop_constraint(
        op.f("ck_catalog_items_components_bundle_only"), "catalog_items", type_="check"
    )
    op.drop_constraint(op.f("ck_catalog_items_kind_code"), "catalog_items", type_="check")
    op.create_check_constraint(op.f("ck_catalog_items_kind_code"), "catalog_items", KINDS_BEFORE)
    op.drop_column("catalog_items", "components")
    op.drop_index(op.f("ix_work_items_tenant_order"), table_name="work_items")
    op.drop_constraint(op.f("fk_work_items_order"), "work_items", type_="foreignkey")
    op.drop_column("work_items", "order_id")
    op.drop_table(TABLE)
