"""The reporting role may read software licences (BID-058, PR 2 of lane B's plan; lane A).

PLACEHOLDER NUMBER: 9012 until the coordinator books the real one at its migration turn; then the
file, `revision` and the tests' constant are renamed and `down_revision` re-pointed to main's head.

Grant only: SELECT for supportx_report on exactly the tables the new licence report source reads
(assets/service/licence_reporting.py), and on those tables only the columns it reads. A licence's
keys (`keys_sealed`, `key_count`, `licence_key_hint` is on installations) and its receipt key,
its description and its order line are never granted, so no later report can read them; nor is
anything of a title but the columns its groupings read. Nothing else changes: no table, column,
index or policy; the tables' RLS stays forced, so a report reads only its own tenant's rows.

Down: the grants go back (reports on licences then refuse, as before).

Revision ID: 9012
Revises: 0295 (main's head when written; re-pointed at its queue turn)
Created: 2026-12-29
"""

from collections.abc import Sequence

from migrations.helpers import grant_report_columns, revoke_report

revision: str = "9012"
down_revision: str | None = "0295"  # main's head when written (placeholder, re-pointed later)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Each table and the columns the source reads (tenant_id for RLS, deleted_at for the trash).
COLUMNS: dict[str, tuple[str, ...]] = {
    "software_licences": (
        "id",
        "tenant_id",
        "display_id",
        "title_id",
        "licence_type_id",
        "kind",
        "name",
        "option",
        "quantity",
        "org_wide",
        "site_id",
        "department_id",
        "owner_id",
        "cost_centre_id",
        "vendor_id",
        "acquired_on",
        "expires_on",
        "renewal",
        "renewal_months",
        "purchase_cost",
        "currency",
        "deleted_at",
    ),
    "software_titles": (
        "id",
        "tenant_id",
        "manufacturer_id",
        "category_id",
        "type_id",
        "deleted_at",
    ),
    "software_allocations": (
        "id",
        "tenant_id",
        "licence_id",
        "installation_id",
        "released_at",
        "deleted_at",
    ),
    "software_installations": ("id", "tenant_id", "uninstalled_at", "deleted_at"),
}


def upgrade() -> None:
    """Grants the reporting role SELECT on the columns the licence source reads."""
    for table, columns in COLUMNS.items():
        grant_report_columns(table, columns)


def downgrade() -> None:
    """Takes them back."""
    for table in reversed(COLUMNS):
        revoke_report(table)
