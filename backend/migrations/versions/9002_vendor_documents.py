"""Vendor documents and their expiry reminders (item 34, VMQA-84 S2; Haider Q2).

Expand only, no data step:
- `vendor_documents`: a vendor's document with a type (trade licence, tax registration,
  insurance, NDA, bank letter, other), a reference, issue and expiry dates and notes; its files
  through the shared files service (`file_links` owner `vendor_document`).
- `vendor_document_reminders`: each expiry reminder written once per document, period and lead
  time (a unique key), so a rerun or a restart sends nothing twice; `sent` false for a lead time
  passed over (as contract_reminders, 0246/0262).
- `file_links.owner_type` gains `vendor_document`. The CHECK is rewritten from the list in
  force at this migration's parent: at the re-point, compare OWNER_TYPES_BEFORE with the live
  parent database's CHECK (never the file numbers).

Tenant-scoped with RLS forced, through migrations/helpers.py only; every index starts with
tenant_id. The downgrade refuses while any tenant has a vendor document (rule 5h).

Revision ID: 9002 (placeholder: the coordinator gives the number at its queue turn)
Revises: 9001 (item 34 S1; re-pointed with it)
Created: 2026-12-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

revision: str = "9002"
down_revision: str | None = "9001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DOCUMENTS = "vendor_documents"
REMINDERS = "vendor_document_reminders"
FILES = "file_links"
TYPES = ("trade_licence", "tax_registration", "insurance", "nda", "bank_letter", "other")
OWNER_CHECK = "ck_file_links_owner_type"
OWNER_TYPES_BEFORE = ("work_item", "conversation_entry", "draft", "branding", "kb_article",
                      "asset_disposal", "asset", "kb_import", "software_licence", "import_run",
                      "contract", "purchase_invoice")  # fmt: skip
OWNER_TYPES_AFTER = (*OWNER_TYPES_BEFORE, "vendor_document")


def _in(column: str, codes: Sequence[str]) -> str:
    return f"{column} IN (" + ", ".join(f"'{c}'" for c in codes) + ")"


def _tenant_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["tenant_id"],
        ["tenants.id"],
        name=op.f(f"fk_{table}_tenant_id_tenants"),
        ondelete="RESTRICT",
    )


def upgrade() -> None:
    """The documents, their reminders, and the files' new owner type."""
    op.create_table(
        DOCUMENTS,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("vendor_id", sa.Uuid(), nullable=False),
        sa.Column("document_type", sa.String(length=32), nullable=False),
        sa.Column("reference", sa.String(length=120), nullable=True),
        sa.Column("issued_on", sa.Date(), nullable=True),
        sa.Column("expires_on", sa.Date(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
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
        sa.CheckConstraint(_in("document_type", TYPES), name=op.f(f"ck_{DOCUMENTS}_type_code")),
        sa.CheckConstraint(
            "notes IS NULL OR length(notes) <= 2000", name=op.f(f"ck_{DOCUMENTS}_notes_length")
        ),
        sa.CheckConstraint(
            "expires_on IS NULL OR issued_on IS NULL OR expires_on >= issued_on",
            name=op.f(f"ck_{DOCUMENTS}_expires_after_issued"),
        ),
        _tenant_fk(DOCUMENTS),
        sa.ForeignKeyConstraint(
            ["tenant_id", "vendor_id"],
            ["vendors.tenant_id", "vendors.id"],
            name=f"fk_{DOCUMENTS}_vendor",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{DOCUMENTS}")),
        sa.UniqueConstraint("tenant_id", "id", name=f"uq_{DOCUMENTS}_tenant_id_id"),
    )
    op.create_index(f"ix_{DOCUMENTS}_vendor", DOCUMENTS, ["tenant_id", "vendor_id"])
    # The expiring view and the reminder sweep: live documents by expiry date.
    op.create_index(
        f"ix_{DOCUMENTS}_expires",
        DOCUMENTS,
        ["tenant_id", "expires_on"],
        postgresql_where=sa.text("deleted_at IS NULL AND expires_on IS NOT NULL"),
    )

    op.create_table(
        REMINDERS,
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("document_id", sa.Uuid(), nullable=False),
        sa.Column("expires_on", sa.Date(), nullable=False),
        sa.Column("days", sa.Integer(), nullable=False),
        sa.Column("sent", sa.Boolean(), server_default="true", nullable=False),
        sa.CheckConstraint("days >= 0", name=op.f(f"ck_{REMINDERS}_days_not_negative")),
        _tenant_fk(REMINDERS),
        sa.ForeignKeyConstraint(
            ["tenant_id", "document_id"],
            [f"{DOCUMENTS}.tenant_id", f"{DOCUMENTS}.id"],
            name=f"fk_{REMINDERS}_document",
        ),
        sa.PrimaryKeyConstraint("tenant_id", "id", name=op.f(f"pk_{REMINDERS}")),
        sa.UniqueConstraint(
            "tenant_id", "document_id", "expires_on", "days", name=f"uq_{REMINDERS}_due"
        ),
    )

    enable_tenant_rls(DOCUMENTS)
    grant_app(DOCUMENTS, ("SELECT", "INSERT", "UPDATE"))  # soft delete only
    enable_actor_audit(DOCUMENTS)
    # Written once, never edited (the unique key makes a rerun a no-op).
    enable_tenant_rls(REMINDERS)
    grant_app(REMINDERS, ("SELECT", "INSERT"))

    op.drop_constraint(op.f(OWNER_CHECK), FILES, type_="check")
    op.create_check_constraint(op.f(OWNER_CHECK), FILES, _in("owner_type", OWNER_TYPES_AFTER))


def downgrade() -> None:
    """Refuse while any tenant has a vendor document (rule 5h); else drop everything."""
    conn = op.get_bind()
    for tenant in conn.execute(sa.text("SELECT audit_tenant_ids()")).scalars().all():
        conn.execute(sa.text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
        held = conn.execute(
            sa.text(
                "SELECT (SELECT count(*) FROM vendor_documents WHERE tenant_id = :t)"
                " + (SELECT count(*) FROM file_links WHERE tenant_id = :t"
                "    AND owner_type = 'vendor_document')"
            ),
            {"t": str(tenant)},
        ).scalar_one()
        if held:
            msg = f"9002 downgrade refused: tenant {tenant} has {held} vendor documents (rule 5h)"
            raise RuntimeError(msg)
    conn.execute(sa.text("SELECT set_config('app.tenant_id', '', true)"))
    op.drop_constraint(op.f(OWNER_CHECK), FILES, type_="check")
    op.create_check_constraint(op.f(OWNER_CHECK), FILES, _in("owner_type", OWNER_TYPES_BEFORE))
    op.drop_table(REMINDERS)
    op.drop_table(DOCUMENTS)
