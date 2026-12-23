"""WP-065 B5: a purchase order's invoices and the three-way match (PUR-011, PUR-012).

- `po_invoices`: the vendor's invoice number (once per order among live invoices, case aside),
  received and due dates, the amount in the order's currency, comments, the payment reminder
  flag and the day it went, and the match's answer: `matched`, `flagged` (with the reasons), or
  a person's `accepted` / `disputed` with who, when and why. A child of its order: changed
  under the order's version (rule g), soft delete.
- `po_invoice_lines`: how many of which order line the invoice bills, at what unit price.
  Replaced with their invoice (the order's version guards them).
- `purchase_orders.status` gains `invoice_received` (PUR-011 AC1).
- `procurement_settings` gains the match tolerance: a percent and an amount, both 0 by default
  (any difference is flagged).
- `file_links.owner_type` gains `purchase_invoice` (attachments through the files service).
  Both CHECKs are rewritten from the live parent's lists (the 0269 lesson; the migration test
  compares them with the database before upgrading).
- RLS forced on both tables, tenant first in every index (rule a).
- **Downgrade:** refused while any tenant has an invoice or an invoice's file (rule 5h); else
  everything above goes back.

Revision ID: 0285
Revises: 0284 (contract documents; re-pointed onto main's head at its queue turn)
Created: 2026-12-23
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.helpers import enable_tenant_rls, grant_app

revision: str = "0285"
down_revision: str | None = "0284"  # main's head at its queue turn (re-pointed then)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INVOICES = "po_invoices"
LINES = "po_invoice_lines"
ORDERS = "purchase_orders"
SETTINGS = "procurement_settings"
FILES = "file_links"

STATUS_CHECK = "ck_purchase_orders_status_code"
STATUSES_BEFORE = ("draft", "pending_approval", "rejected", "approved", "ordered",
                   "partly_received", "received", "closed", "canceled")  # fmt: skip
STATUSES_AFTER = (*STATUSES_BEFORE[:7], "invoice_received", *STATUSES_BEFORE[7:])

OWNER_CHECK = "ck_file_links_owner_type"
OWNER_TYPES_BEFORE = ("work_item", "conversation_entry", "draft", "branding", "kb_article",
                      "asset_disposal", "asset", "kb_import", "software_licence", "import_run",
                      "contract")  # fmt: skip
OWNER_TYPES_AFTER = (*OWNER_TYPES_BEFORE, "purchase_invoice")

MATCH_STATES = ("matched", "flagged", "accepted", "disputed")
MATCH_REASONS = ("over_invoiced", "price_off", "amount_off")


def _in(column: str, codes: Sequence[str]) -> str:
    return f"{column} IN (" + ", ".join(f"'{c}'" for c in codes) + ")"


_REFUSE_IF_ANY = f"""
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT audit_tenant_ids() LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM {INVOICES} WHERE tenant_id = t)
           OR EXISTS (SELECT 1 FROM {FILES} WHERE tenant_id = t
                      AND owner_type = 'purchase_invoice')
           OR EXISTS (SELECT 1 FROM {ORDERS} WHERE tenant_id = t
                      AND status = 'invoice_received') THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has purchase invoices (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""  # noqa: S608 - fixed names, no input


def _audit_columns() -> list[sa.Column[Any]]:  # Any: columns of mixed Python types
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    ]


def upgrade() -> None:
    """Invoices and their lines (RLS), the new status, the tolerance and the files owner."""
    op.create_table(
        INVOICES,
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("purchase_order_id", sa.Uuid(), nullable=False),
        sa.Column("number", sa.String(length=100), nullable=False),
        sa.Column("received_on", sa.Date(), nullable=False),
        sa.Column("due_on", sa.Date(), nullable=True),
        sa.Column("amount", sa.Numeric(16, 2), nullable=False),
        sa.Column("comments", sa.Text(), nullable=True),
        sa.Column("remind", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("reminded_on", sa.Date(), nullable=True),
        sa.Column("match_state", sa.String(length=16), nullable=False),
        sa.Column(
            "match_reasons",
            postgresql.ARRAY(sa.String(length=32)),
            server_default=sa.text("'{}'::varchar[]"),
            nullable=False,
        ),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_reason", sa.String(length=500), nullable=True),
        *_audit_columns(),
        sa.CheckConstraint(
            "length(btrim(number)) BETWEEN 1 AND 100", name=op.f("ck_po_invoices_number_length")
        ),
        sa.CheckConstraint("amount >= 0", name=op.f("ck_po_invoices_amount_not_negative")),
        sa.CheckConstraint(
            "due_on IS NULL OR due_on >= received_on",
            name=op.f("ck_po_invoices_due_after_received"),
        ),
        sa.CheckConstraint(
            "comments IS NULL OR length(comments) <= 2000",
            name=op.f("ck_po_invoices_comments_length"),
        ),
        sa.CheckConstraint(
            _in("match_state", MATCH_STATES), name=op.f("ck_po_invoices_match_state_code")
        ),
        sa.CheckConstraint(
            "match_reasons <@ ARRAY[" + ", ".join(f"'{r}'" for r in MATCH_REASONS) + "]::varchar[]",
            name=op.f("ck_po_invoices_match_reasons_codes"),
        ),
        sa.CheckConstraint(
            "(match_state IN ('accepted', 'disputed')) = (decided_by IS NOT NULL)",
            name=op.f("ck_po_invoices_decided_when_decided"),
        ),
        sa.CheckConstraint(
            "decision_reason IS NULL OR length(btrim(decision_reason)) BETWEEN 1 AND 500",
            name=op.f("ck_po_invoices_decision_reason_length"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_po_invoices_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "purchase_order_id"],
            [f"{ORDERS}.tenant_id", f"{ORDERS}.id"],
            name="fk_po_invoices_order",
        ),
        sa.PrimaryKeyConstraint("tenant_id", "id", name=op.f("pk_po_invoices")),
    )
    op.create_index(
        "uq_po_invoices_number",
        INVOICES,
        ["tenant_id", "purchase_order_id", sa.text("lower(btrim(number))")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_po_invoices_order", INVOICES, ["tenant_id", "purchase_order_id", "received_on"]
    )
    op.create_index(
        "ix_po_invoices_remind",
        INVOICES,
        ["tenant_id", "due_on"],
        postgresql_where=sa.text("remind AND reminded_on IS NULL AND deleted_at IS NULL"),
    )
    enable_tenant_rls(INVOICES)
    grant_app(INVOICES, ("SELECT", "INSERT", "UPDATE"))  # removed by soft delete

    op.create_table(
        LINES,
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("invoice_id", sa.Uuid(), nullable=False),
        sa.Column("purchase_order_line_id", sa.Uuid(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_cost", sa.Numeric(14, 2), nullable=False),
        sa.CheckConstraint(
            "quantity BETWEEN 1 AND 1000000", name=op.f("ck_po_invoice_lines_quantity_range")
        ),
        sa.CheckConstraint(
            "unit_cost >= 0", name=op.f("ck_po_invoice_lines_unit_cost_not_negative")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_po_invoice_lines_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "invoice_id"],
            [f"{INVOICES}.tenant_id", f"{INVOICES}.id"],
            name="fk_po_invoice_lines_invoice",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "purchase_order_line_id"],
            ["purchase_order_lines.tenant_id", "purchase_order_lines.id"],
            name="fk_po_invoice_lines_order_line",
        ),
        sa.PrimaryKeyConstraint("tenant_id", "id", name=op.f("pk_po_invoice_lines")),
        sa.UniqueConstraint(
            "tenant_id", "invoice_id", "purchase_order_line_id", name="uq_po_invoice_lines_line"
        ),
    )
    op.create_index(
        "ix_po_invoice_lines_order_line", LINES, ["tenant_id", "purchase_order_line_id"]
    )
    enable_tenant_rls(LINES)
    grant_app(LINES, ("SELECT", "INSERT", "DELETE"))  # replaced with their invoice

    op.drop_constraint(op.f(STATUS_CHECK), ORDERS, type_="check")
    op.create_check_constraint(op.f(STATUS_CHECK), ORDERS, _in("status", STATUSES_AFTER))

    op.add_column(
        SETTINGS,
        sa.Column(
            "invoice_tolerance_percent", sa.Numeric(5, 2), server_default="0", nullable=False
        ),
    )
    op.add_column(
        SETTINGS,
        sa.Column(
            "invoice_tolerance_amount", sa.Numeric(14, 2), server_default="0", nullable=False
        ),
    )
    op.create_check_constraint(
        op.f("ck_procurement_settings_invoice_tolerance_percent_range"),
        SETTINGS,
        "invoice_tolerance_percent BETWEEN 0 AND 100",
    )
    op.create_check_constraint(
        op.f("ck_procurement_settings_invoice_tolerance_amount_range"),
        SETTINGS,
        "invoice_tolerance_amount >= 0",
    )

    op.drop_constraint(op.f(OWNER_CHECK), FILES, type_="check")
    op.create_check_constraint(op.f(OWNER_CHECK), FILES, _in("owner_type", OWNER_TYPES_AFTER))


def downgrade() -> None:
    """Refused while any tenant has an invoice (rule 5h); else everything goes back."""
    op.execute(_REFUSE_IF_ANY)
    op.drop_constraint(op.f(OWNER_CHECK), FILES, type_="check")
    op.create_check_constraint(op.f(OWNER_CHECK), FILES, _in("owner_type", OWNER_TYPES_BEFORE))
    op.drop_constraint(
        op.f("ck_procurement_settings_invoice_tolerance_amount_range"), SETTINGS, type_="check"
    )
    op.drop_constraint(
        op.f("ck_procurement_settings_invoice_tolerance_percent_range"), SETTINGS, type_="check"
    )
    op.drop_column(SETTINGS, "invoice_tolerance_amount")
    op.drop_column(SETTINGS, "invoice_tolerance_percent")
    op.drop_constraint(op.f(STATUS_CHECK), ORDERS, type_="check")
    op.create_check_constraint(op.f(STATUS_CHECK), ORDERS, _in("status", STATUSES_BEFORE))
    op.drop_table(LINES)
    op.drop_table(INVOICES)
