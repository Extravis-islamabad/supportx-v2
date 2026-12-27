"""The reporting role may read consumable stock levels (VMQA-87; BID-028, BID-029), 0295.

Grant only: SELECT for supportx_report on exactly the three tables the new consumable stock
report source reads (assets/service/stock_reporting.py), and on those tables only the columns
it reads. The consumables' barcode, vendor, unit cost and comment, a stock row's free-text
location, and a rule's people to notify are never granted, so no later report can read them.
Nothing else changes: no table, column, index or policy. The tables' RLS stays as it is (forced,
by `app.tenant_id`), so a report reads only its own tenant's rows; the source keeps the stock
list's own scope on top (ADR-033, as 0124 did for assets).

The downgrade takes the grants back (reports on stock then refuse again, as before).

Revision ID: 0295
Revises: 0289 (main's head; re-pointed at its queue turn: 0291 and 0292 go first)
Created: 2026-12-26
"""

from collections.abc import Sequence

from migrations.helpers import grant_report_columns, revoke_report

revision: str = "0295"
down_revision: str | None = "0292"  # main's head at its queue turn (D-248, #1108)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Each table and the columns the source reads (tenant_id for RLS, deleted_at to leave the trash out).
COLUMNS: dict[str, tuple[str, ...]] = {
    "asset_consumables": ("id", "tenant_id", "product_id", "deleted_at"),
    "asset_consumable_stocks": (
        "id",
        "tenant_id",
        "consumable_id",
        "site_id",
        "quantity",
        "low_alerted_at",
        "deleted_at",
    ),
    "asset_stock_rules": ("id", "tenant_id", "product_id", "site_id", "min_quantity", "deleted_at"),
}


def upgrade() -> None:
    """Grants the reporting role SELECT on the columns the stock source reads."""
    for table, columns in COLUMNS.items():
        grant_report_columns(table, columns)


def downgrade() -> None:
    """Takes them back."""
    for table in reversed(COLUMNS):
        revoke_report(table)
