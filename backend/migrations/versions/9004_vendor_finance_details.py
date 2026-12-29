"""A vendor's tax numbers, payment terms, structured address and bank details (item 34 S3, D-256).

Expand only, nullable columns on `vendors`, no data step (no new table, so no new RLS policy; the
table's own policy covers them):
- `ntn`, `sales_tax_number`: tax registration numbers (letters, digits, hyphens; domain check).
- `payment_terms_days` (0..365, 0 = on receipt; CHECK) and `payment_terms_note`.
- `address_line1`, `address_line2`, `city`, `region`, `postal_code`, `country` (ISO 3166-1
  alpha-2; CHECK). The old free-text `address` stays and is never parsed (expand/contract).
- `bank_name`, `bank_account_title`, `bank_iban_sealed` (the IBAN sealed with the field cipher,
  purpose `field.procurement.vendor_iban`, bound to the vendor) and `bank_iban_last4` (the mask).
  Who may see, change or reveal them is one named policy check in the service (D-256).

The downgrade refuses while any tenant has any of these filled in (rule 5h).

Revision ID: 9004 (placeholder: the coordinator gives the number at its queue turn)
Revises: 9002 (item 34 S2; re-pointed with it)
Created: 2026-12-29
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "9004"
down_revision: str | None = "9002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

VENDORS = "vendors"
TERMS_DAYS_MAX = 365
COLUMNS: tuple[tuple[str, sa.types.TypeEngine[Any]], ...] = (  # Any: each column its own type
    ("ntn", sa.String(32)),
    ("sales_tax_number", sa.String(32)),
    ("payment_terms_days", sa.SmallInteger()),
    ("payment_terms_note", sa.String(200)),
    ("address_line1", sa.String(200)),
    ("address_line2", sa.String(200)),
    ("city", sa.String(120)),
    ("region", sa.String(120)),
    ("postal_code", sa.String(20)),
    ("country", sa.String(2)),
    ("bank_name", sa.String(120)),
    ("bank_account_title", sa.String(200)),
    ("bank_iban_sealed", sa.Text()),
    ("bank_iban_last4", sa.String(4)),
)


def upgrade() -> None:
    """The columns and their CHECKs."""
    for name, type_ in COLUMNS:
        op.add_column(VENDORS, sa.Column(name, type_, nullable=True))
    op.create_check_constraint(
        op.f(f"ck_{VENDORS}_payment_terms_days_range"),
        VENDORS,
        f"payment_terms_days IS NULL OR payment_terms_days BETWEEN 0 AND {TERMS_DAYS_MAX}",
    )
    op.create_check_constraint(
        op.f(f"ck_{VENDORS}_country_code"), VENDORS, "country IS NULL OR country ~ '^[A-Z]{2}$'"
    )
    # A sealed IBAN always has its mask, and a mask never stands without one.
    op.create_check_constraint(
        op.f(f"ck_{VENDORS}_iban_mask_pair"),
        VENDORS,
        "(bank_iban_sealed IS NULL) = (bank_iban_last4 IS NULL)",
    )
    # Only ever a sealed blob (the field cipher's prefix), never a clear IBAN.
    op.create_check_constraint(
        op.f(f"ck_{VENDORS}_iban_sealed"),
        VENDORS,
        "bank_iban_sealed IS NULL OR bank_iban_sealed LIKE 'sx2:%'",
    )


def downgrade() -> None:
    """Refuse while any tenant has any of these filled in (rule 5h); else drop them."""
    conn = op.get_bind()
    filled = " OR ".join(f"{name} IS NOT NULL" for name, _ in COLUMNS)
    for tenant in conn.execute(sa.text("SELECT audit_tenant_ids()")).scalars().all():
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
        held = conn.execute(
            sa.text(f"SELECT count(*) FROM vendors WHERE tenant_id = :t AND ({filled})"),  # noqa: S608 - column names are this file's constants
            {"t": str(tenant)},
        ).scalar_one()
        if held:
            msg = f"9004 downgrade refused: tenant {tenant} has {held} vendors with S3 details"
            raise RuntimeError(msg)
    conn.execute(sa.text("SELECT set_config('app.tenant_id', '', true)"))
    for check in ("iban_sealed", "iban_mask_pair", "country_code", "payment_terms_days_range"):
        op.drop_constraint(op.f(f"ck_{VENDORS}_{check}"), VENDORS, type_="check")
    for name, _ in reversed(COLUMNS):
        op.drop_column(VENDORS, name)
