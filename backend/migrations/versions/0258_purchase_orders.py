"""Purchase orders (WP-065 B1; PUR-005..008), 0258.

Expand only, no data step:
- `purchase_orders`: the order. `display_id` PO-n from the per-tenant counter; the vendor, the
  contract it buys under and the requester are same-tenant foreign keys; the delivery site is an
  organization unit by ID (rule e). Money is in `currency` (the tenant's one currency, stored per
  row as on contracts); `subtotal`, `tax_amount` and `total` are kept by the service on every line
  change, so the list can sort and filter on the total (for readers holding
  purchase_orders.view_costs only, D-164). `custom` (JSONB, GIN) is kept for custom fields.
- `purchase_order_lines`: the order's lines, changed with the order (its version and history).
  Lines are added, changed and removed while the order is a draft; receiving (B3) updates
  `received_quantity`. The catalogue product is an assets ID (rule e).

Every table is tenant-scoped with RLS forced, through migrations/helpers.py only; every index
starts with tenant_id. The downgrade refuses while any tenant has an order (rule 5h), per tenant
with app.tenant_id set.

Revision ID: 0258
Revises: 0246 (main's head today; re-pointed at its queue turn)
Created: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

revision: str = "0258"
down_revision: str | None = "0246"  # re-pointed to main's head at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ORDERS = "purchase_orders"
LINES = "purchase_order_lines"
STATUSES = (
    "draft",
    "pending_approval",
    "approved",
    "ordered",
    "partly_received",
    "received",
    "closed",
    "canceled",
)
KINDS = ("asset", "consumable", "software", "service")
SEARCH_VECTOR = (
    "sx_search_vector(title || ' ' || display_id || ' ' || replace(display_id, '-', ' '),"
    " coalesce(cost_centre, '') || ' ' || coalesce(notes, ''))"
)


def _codes(column: str, codes: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{c}'" for c in codes) + ")"


def _tenant_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["tenant_id"],
        ["tenants.id"],
        name=op.f(f"fk_{table}_tenant_id_tenants"),
        ondelete="RESTRICT",
    )


def _ck(table: str, sql: str, name: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(sql, name=op.f(f"ck_{table}_{name}"))


def upgrade() -> None:
    """The order and its lines."""
    op.create_table(
        ORDERS,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("display_id", sa.String(length=20), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("vendor_id", sa.Uuid(), nullable=False),
        sa.Column("contract_id", sa.Uuid(), nullable=True),
        sa.Column("requester_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="draft", nullable=False),
        sa.Column("cost_centre", sa.String(length=100), nullable=True),
        sa.Column("deliver_site_id", sa.Uuid(), nullable=True),
        sa.Column("deliver_note", sa.String(length=300), nullable=True),
        sa.Column("needed_by", sa.Date(), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("tax_rate", sa.Numeric(5, 2), nullable=True),
        sa.Column("subtotal", sa.Numeric(16, 2), server_default="0", nullable=False),
        sa.Column("tax_amount", sa.Numeric(16, 2), server_default="0", nullable=False),
        sa.Column("total", sa.Numeric(16, 2), server_default="0", nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("status_changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("custom", postgresql.JSONB(), server_default="{}", nullable=False),
        sa.Column(
            "search_vector",
            postgresql.TSVECTOR(),
            sa.Computed(SEARCH_VECTOR, persisted=True),
            nullable=True,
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
        _ck(ORDERS, "length(btrim(title)) BETWEEN 1 AND 200", "title_length"),
        _ck(ORDERS, _codes("status", STATUSES), "status_code"),
        _ck(ORDERS, "currency ~ '^[A-Z]{3}$'", "currency_code"),
        _ck(ORDERS, "tax_rate IS NULL OR (tax_rate >= 0 AND tax_rate <= 100)", "tax_rate_range"),
        _ck(
            ORDERS,
            "subtotal >= 0 AND tax_amount >= 0 AND total = subtotal + tax_amount",
            "totals",
        ),
        _ck(ORDERS, "cost_centre IS NULL OR length(cost_centre) <= 100", "cost_centre_length"),
        _ck(ORDERS, "deliver_note IS NULL OR length(deliver_note) <= 300", "deliver_note_length"),
        _ck(ORDERS, "notes IS NULL OR length(notes) <= 10000", "notes_length"),
        _tenant_fk(ORDERS),
        sa.ForeignKeyConstraint(
            ["tenant_id", "vendor_id"],
            ["vendors.tenant_id", "vendors.id"],
            name="fk_purchase_orders_vendor",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "contract_id"],
            ["contracts.tenant_id", "contracts.id"],
            name="fk_purchase_orders_contract",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "requester_id"],
            ["users.tenant_id", "users.id"],
            name="fk_purchase_orders_requester",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{ORDERS}")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_purchase_orders_tenant_id_id"),
        sa.UniqueConstraint(
            "tenant_id", "display_id", name="uq_purchase_orders_tenant_id_display_id"
        ),
    )
    for name, cols in (
        ("ix_purchase_orders_tenant_updated", ["tenant_id", "updated_at", "id"]),
        ("ix_purchase_orders_tenant_status", ["tenant_id", "status", "needed_by", "id"]),
        ("ix_purchase_orders_tenant_vendor", ["tenant_id", "vendor_id", "id"]),
        ("ix_purchase_orders_tenant_contract", ["tenant_id", "contract_id"]),
        ("ix_purchase_orders_tenant_requester", ["tenant_id", "requester_id"]),
    ):
        op.create_index(name, ORDERS, cols)
    op.create_index("ix_purchase_orders_custom", ORDERS, ["custom"], postgresql_using="gin")
    op.create_index(
        "ix_purchase_orders_search_vector", ORDERS, ["search_vector"], postgresql_using="gin"
    )

    op.create_table(
        LINES,
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("purchase_order_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("item_text", sa.String(length=300), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=True),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_cost", sa.Numeric(14, 2), nullable=True),
        sa.Column("received_quantity", sa.Integer(), server_default="0", nullable=False),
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
        _ck(LINES, _codes("kind", KINDS), "kind_code"),
        _ck(LINES, "length(btrim(item_text)) BETWEEN 1 AND 300", "item_text_length"),
        _ck(LINES, "quantity BETWEEN 1 AND 1000000", "quantity_range"),
        _ck(LINES, "received_quantity >= 0 AND received_quantity <= quantity", "received_range"),
        _ck(LINES, "unit_cost IS NULL OR unit_cost >= 0", "unit_cost_not_negative"),
        _tenant_fk(LINES),
        sa.ForeignKeyConstraint(
            ["tenant_id", "purchase_order_id"],
            [f"{ORDERS}.tenant_id", f"{ORDERS}.id"],
            name="fk_purchase_order_lines_order",
        ),
        sa.PrimaryKeyConstraint("tenant_id", "id", name=op.f(f"pk_{LINES}")),
    )
    op.create_index(
        "ix_purchase_order_lines_order", LINES, ["tenant_id", "purchase_order_id", "position"]
    )
    op.create_index("ix_purchase_order_lines_product", LINES, ["tenant_id", "product_id"])

    for table in (ORDERS, LINES):
        enable_tenant_rls(table)
    grant_app(ORDERS, ("SELECT", "INSERT", "UPDATE"))  # soft delete only
    enable_actor_audit(ORDERS)
    # A draft's lines are added, changed and removed; the order's history records each.
    grant_app(LINES, ("SELECT", "INSERT", "UPDATE", "DELETE"))


# Each tenant's rows are visible only with its app.tenant_id set (RLS FORCE).
_REFUSE_IF_ANY = f"""
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM {ORDERS}) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has purchase orders (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""  # noqa: S608 - fixed table names, no input


def downgrade() -> None:
    """Drops the order tables only while no tenant has an order."""
    op.execute(_REFUSE_IF_ANY)
    for table in (LINES, ORDERS):
        op.drop_table(table)  # its indexes and policies go with it
