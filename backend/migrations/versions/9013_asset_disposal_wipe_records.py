"""A data-wipe record before disposing of a device that stores data (B9 data-wipe, D-257; lane B).

PLACEHOLDER NUMBER: 9013 until the coordinator books the real one at its migration turn (after
0299's disposal approval and lane A's 9058 `holds_data`). Until then it is the merge point of
those two unmerged placeholders, `down_revision = ("0299", "9058")`, so local tests have one
head; at its turn it becomes linear: the file, `revision` and the tests' constant are renamed and
`down_revision` re-pointed to main's head. The owner-type check below is rewritten from 0285's
list: at the re-point, compare it with the live parent's check (a later migration may have added
an owner type).

- `asset_disposal_wipes`: how an asset's data was wiped before it is disposed of: the method
  (NIST SP 800-88's clear, purge and destroy, a vendor's service, or other with a note), the day,
  who wiped it (a person; for a vendor's service the vendor instead, procurement's, no
  cross-module key) and the certificate (a file of the shared files service). One live record per
  asset not yet disposed (a partial unique index); disposing of the asset marks it consumed
  (`consumed_at`), so a later disposal (after a restore) needs a new one. The certificate rule
  (required for some methods) is the service's, one constant, never a check here.
- `file_links.owner_type` gains `asset_disposal_wipe` (the certificate).

Tenant-scoped with RLS forced, through migrations/helpers.py only; every index starts with
tenant_id. The app never hard-deletes a record (SELECT, INSERT, UPDATE; removing one is a soft
delete). Expand only, no data step. The downgrade refuses while any tenant has a record or a
certificate (rule 5h).

Revision ID: 9013
Revises: 0299, 9058 (both unmerged placeholders; linear when re-pointed at its queue turn)
Created: 2026-12-29
"""

from collections.abc import Sequence
from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

if TYPE_CHECKING:
    from datetime import datetime

revision: str = "9013"
# A merge of the two placeholders while neither is on main; one parent once re-pointed.
down_revision: str | Sequence[str] | None = ("0299", "9058")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WIPES = "asset_disposal_wipes"
FILES = "file_links"
METHODS = (
    "overwrite",
    "cryptographic_erase",
    "degauss",
    "physical_destruction",
    "vendor_service",
    "other",
)
NOTE_MAX = 1000

OWNER_CHECK = "ck_file_links_owner_type"
# 0285's list (the last migration that rewrote the check when this was written).
OWNER_TYPES_BEFORE = ("work_item", "conversation_entry", "draft", "branding", "kb_article",
                      "asset_disposal", "asset", "kb_import", "software_licence", "import_run",
                      "contract", "purchase_invoice")  # fmt: skip
OWNER_TYPES_AFTER = (*OWNER_TYPES_BEFORE, "asset_disposal_wipe")


def _in(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _timestamp(name: str) -> "sa.Column[datetime]":
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def upgrade() -> None:
    """The wipe records with their RLS, and the certificate's owner type."""
    op.create_table(
        WIPES,
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), server_default="1", nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column("method", sa.String(30), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("wiped_on", sa.Date(), nullable=False),
        sa.Column("wiped_by_id", sa.Uuid(), nullable=True),
        sa.Column("vendor_id", sa.Uuid(), nullable=True),  # procurement's: no cross-module key
        sa.Column("certificate_file_id", sa.Uuid(), nullable=True),  # the shared files service
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(_in("method", METHODS), name=op.f(f"ck_{WIPES}_method")),
        # `other` says what was done; a note is at most NOTE_MAX characters.
        sa.CheckConstraint(
            "method <> 'other' OR (note IS NOT NULL AND length(btrim(note)) > 0)",
            name=op.f(f"ck_{WIPES}_note_for_other"),
        ),
        sa.CheckConstraint(
            f"note IS NULL OR length(note) <= {NOTE_MAX}", name=op.f(f"ck_{WIPES}_note_length")
        ),
        # A vendor's service names the vendor, and only it does.
        sa.CheckConstraint(
            "(method = 'vendor_service') = (vendor_id IS NOT NULL)",
            name=op.f(f"ck_{WIPES}_vendor"),
        ),
        # Every other method names the person who wiped it.
        sa.CheckConstraint(
            "method = 'vendor_service' OR wiped_by_id IS NOT NULL",
            name=op.f(f"ck_{WIPES}_wiped_by"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f(f"fk_{WIPES}_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "asset_id"],
            ["assets.tenant_id", "assets.id"],
            name="fk_asset_disposal_wipes_asset",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "wiped_by_id"],
            ["users.tenant_id", "users.id"],
            name="fk_asset_disposal_wipes_wiped_by",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{WIPES}")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_asset_disposal_wipes_tenant_id_id"),
    )
    # One live record per asset not yet disposed: disposing consumes it, a new disposal (after a
    # restore) needs a new one.
    op.create_index(
        "uq_asset_disposal_wipes_live",
        WIPES,
        ["tenant_id", "asset_id"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL AND consumed_at IS NULL"),
    )
    # The asset's records, newest first (its card after disposal, and its history).
    op.create_index("ix_asset_disposal_wipes_asset", WIPES, ["tenant_id", "asset_id", "created_at"])
    enable_tenant_rls(WIPES)
    enable_actor_audit(WIPES)
    grant_app(WIPES, ("SELECT", "INSERT", "UPDATE"))  # removing one is a soft delete (rule 6)

    op.drop_constraint(op.f(OWNER_CHECK), FILES, type_="check")
    op.create_check_constraint(op.f(OWNER_CHECK), FILES, _in("owner_type", OWNER_TYPES_AFTER))


_REFUSE_IF_ANY = f"""
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT audit_tenant_ids() LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM {WIPES} WHERE tenant_id = t)
           OR EXISTS (SELECT 1 FROM {FILES} WHERE tenant_id = t
                      AND owner_type = 'asset_disposal_wipe') THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has data-wipe records (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""  # noqa: S608 - fixed names, no input


def downgrade() -> None:
    """Refused while any tenant has a wipe record or a certificate (rule 5h); else all goes."""
    op.execute(_REFUSE_IF_ANY)
    op.drop_constraint(op.f(OWNER_CHECK), FILES, type_="check")
    op.create_check_constraint(op.f(OWNER_CHECK), FILES, _in("owner_type", OWNER_TYPES_BEFORE))
    op.drop_table(WIPES)
