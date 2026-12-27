"""WP-065 B3-1: goods received against a purchase order (receipts and their lines).

- `po_receipts`: one delivery taken in (display ID `RCV-n` from the tenant's counter), who took it
  in, when and at which site, an optional note. `po_receipt_lines`: how many of which order line came in, with
  any serial numbers read off the boxes.
- **Append-only:** a receipt records what physically arrived, so the app role may read and add,
  never change or remove (no UPDATE or DELETE grant). A mistake is put right by a later document,
  never by rewriting this one. Hence no `version` (rule g covers records people edit).
- `procurement_settings.receive_separation` (default ON, Haider: no self-approval on money): a
  person who approved an order may not receive it.
- RLS forced on both tables, tenant first in every index (rule a).
- **Downgrade:** refused while any tenant has a receipt (rule 5h: goods received are records
  people made); else both tables and the setting go.

Revision ID: 0276
Revises: 0275 (main's head at its queue turn, after L3)
Created: 2026-12-17
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.helpers import enable_tenant_rls, grant_app

revision: str = "0276"
down_revision: str | None = "0275"  # main's head at its queue turn (after L3; re-pointed then)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RECEIPTS = "po_receipts"
LINES = "po_receipt_lines"
SETTINGS = "procurement_settings"

_REFUSE_IF_ANY = f"""
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM {RECEIPTS}) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has goods receipts (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""  # noqa: S608 - a fixed table name, no input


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
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),  # convention; unused
    ]


def upgrade() -> None:
    """Receipts and their lines (RLS, append-only grants), and the separation setting."""
    op.create_table(
        RECEIPTS,
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("purchase_order_id", sa.Uuid(), nullable=False),
        sa.Column("display_id", sa.String(length=20), nullable=False),
        sa.Column("received_by", sa.Uuid(), nullable=False),
        sa.Column(
            "received_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("note", sa.Text(), nullable=True),
        # Where it was taken in (organization's site; no foreign key, rule e): the order's
        # delivery site by default; stock needs one, an asset may have none.
        sa.Column("site_id", sa.Uuid(), nullable=True),
        *_audit_columns(),
        sa.CheckConstraint(
            "note IS NULL OR length(note) <= 2000", name=op.f("ck_po_receipts_note_length")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_po_receipts_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "purchase_order_id"],
            ["purchase_orders.tenant_id", "purchase_orders.id"],
            name="fk_po_receipts_order",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "received_by"],
            ["users.tenant_id", "users.id"],
            name="fk_po_receipts_received_by",
        ),
        sa.PrimaryKeyConstraint("tenant_id", "id", name=op.f("pk_po_receipts")),
        sa.UniqueConstraint("tenant_id", "display_id", name="uq_po_receipts_display_id"),
    )
    op.create_index(
        "ix_po_receipts_order", RECEIPTS, ["tenant_id", "purchase_order_id", "received_at"]
    )
    enable_tenant_rls(RECEIPTS)
    grant_app(RECEIPTS, ("SELECT", "INSERT"))

    op.create_table(
        LINES,
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("receipt_id", sa.Uuid(), nullable=False),
        sa.Column("purchase_order_line_id", sa.Uuid(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column(
            "serials",
            postgresql.ARRAY(sa.String(length=100)),
            server_default=sa.text("'{}'::varchar[]"),
            nullable=False,
        ),
        *_audit_columns(),
        sa.CheckConstraint(
            "quantity BETWEEN 1 AND 1000000", name=op.f("ck_po_receipt_lines_quantity_range")
        ),
        sa.CheckConstraint(
            "cardinality(serials) <= quantity", name=op.f("ck_po_receipt_lines_serials_count")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_po_receipt_lines_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "receipt_id"],
            [f"{RECEIPTS}.tenant_id", f"{RECEIPTS}.id"],
            name="fk_po_receipt_lines_receipt",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "purchase_order_line_id"],
            ["purchase_order_lines.tenant_id", "purchase_order_lines.id"],
            name="fk_po_receipt_lines_order_line",
        ),
        sa.PrimaryKeyConstraint("tenant_id", "id", name=op.f("pk_po_receipt_lines")),
        sa.UniqueConstraint(
            "tenant_id", "receipt_id", "purchase_order_line_id", name="uq_po_receipt_lines_line"
        ),
    )
    op.create_index(
        "ix_po_receipt_lines_order_line", LINES, ["tenant_id", "purchase_order_line_id"]
    )
    enable_tenant_rls(LINES)
    grant_app(LINES, ("SELECT", "INSERT"))

    op.add_column(
        SETTINGS,
        sa.Column(
            "receive_separation", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
    )


def downgrade() -> None:
    """Refused while any tenant has a receipt (rule 5h); else the tables and the setting go."""
    op.execute(_REFUSE_IF_ANY)
    op.drop_column(SETTINGS, "receive_separation")
    op.drop_table(LINES)  # its indexes and policies go with it
    op.drop_table(RECEIPTS)
