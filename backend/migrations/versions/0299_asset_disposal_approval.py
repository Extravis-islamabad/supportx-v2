"""Disposal approval (WP-065 B9; D-232, REQ-AST-064), 0299.

- `asset_settings` gains the setting: `disposal_approval_mode` (off, the default and today's
  one-step disposal; all; product_types), `disposal_approval_stages` (JSONB, the stages:
  [{people, groups, roles, rule}], checked by the service when saved) and
  `disposal_approval_owner_first` (the asset's cost-centre owner, B7, as an optional first stage).
- `asset_disposal_approval_types`: the product types of `product_types` mode; a listed type
  covers its subtree (0140's tree), resolved when a disposal is requested or tried.
- `asset_disposal_requests`: a request with the disposal's values as requested (date, reason,
  method, cost, currency, the components choice), its status (pending, approved, rejected,
  withdrawn, completed, voided), the engine's round, who decided and when, and the disposal record
  once done. One open (pending or approved) request per asset: a partial unique index.

Tenant-scoped with RLS forced, through migrations/helpers.py only; every index starts with
tenant_id. Requests are never deleted by the app (SELECT, INSERT, UPDATE); a type link is a real
delete (the settings' history says which types changed). Expand only, no data step. The
downgrade refuses while any tenant has a request, a listed type or the setting on (rule 5h).

Revision ID: 0299
Revises: 0295 (main's head when this was written; re-pointed at its queue turn)
Created: 2026-12-28
"""

from collections.abc import Sequence
from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

if TYPE_CHECKING:
    from datetime import datetime

revision: str = "0299"
down_revision: str | None = "0295"  # main's head when written; re-pointed at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SETTINGS = "asset_settings"
TYPES = "asset_disposal_approval_types"
REQUESTS = "asset_disposal_requests"
MODES = ("off", "all", "product_types")
STATUSES = ("pending", "approved", "rejected", "withdrawn", "completed", "voided")
OPEN = ("pending", "approved")
# The same list as 0108's check on asset_disposals.
METHODS = ("resale", "recycling", "donation", "destruction", "returned_to_vendor", "other")
COMPONENTS = ("detach", "dispose")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _timestamp(name: str) -> "sa.Column[datetime]":
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def _settings() -> None:
    op.add_column(
        SETTINGS,
        sa.Column("disposal_approval_mode", sa.String(20), server_default="off", nullable=False),
    )
    op.add_column(
        SETTINGS,
        sa.Column(
            "disposal_approval_stages",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        SETTINGS,
        sa.Column(
            "disposal_approval_owner_first",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )
    op.create_check_constraint(
        op.f(f"ck_{SETTINGS}_disposal_approval_mode"),
        SETTINGS,
        _in("disposal_approval_mode", MODES),
    )
    op.create_check_constraint(
        op.f(f"ck_{SETTINGS}_disposal_approval_stages"),
        SETTINGS,
        "jsonb_typeof(disposal_approval_stages) = 'array'",
    )


def _types() -> None:
    op.create_table(
        TYPES,
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("product_type_id", sa.Uuid(), nullable=False),
        _timestamp("created_at"),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f(f"fk_{TYPES}_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "product_type_id"],
            ["asset_product_types.tenant_id", "asset_product_types.id"],
            name="fk_asset_disposal_approval_types_type",
        ),
        sa.PrimaryKeyConstraint("tenant_id", "product_type_id", name=op.f(f"pk_{TYPES}")),
    )
    enable_tenant_rls(TYPES)
    grant_app(TYPES, ("SELECT", "INSERT", "DELETE"))  # a link: the settings' history keeps it


def _requests() -> None:
    op.create_table(
        REQUESTS,
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        _timestamp("created_at"),
        _timestamp("updated_at"),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), server_default="1", nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("asset_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("round", sa.Integer(), server_default="0", nullable=False),
        sa.Column("requester_id", sa.Uuid(), nullable=False),
        sa.Column("disposed_on", sa.Date(), nullable=False),
        sa.Column("method", sa.String(40), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("cost", sa.Numeric(14, 2), nullable=True),
        sa.Column("currency", sa.String(3), nullable=True),
        sa.Column("components", sa.String(10), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by", sa.Uuid(), nullable=True),
        sa.Column("disposal_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint(_in("status", STATUSES), name=op.f(f"ck_{REQUESTS}_status")),
        sa.CheckConstraint(_in("method", METHODS), name=op.f(f"ck_{REQUESTS}_method")),
        sa.CheckConstraint(
            f"components IS NULL OR {_in('components', COMPONENTS)}",
            name=op.f(f"ck_{REQUESTS}_components"),
        ),
        sa.CheckConstraint("length(reason) BETWEEN 1 AND 1000", name=op.f(f"ck_{REQUESTS}_reason")),
        sa.CheckConstraint("cost IS NULL OR cost >= 0", name=op.f(f"ck_{REQUESTS}_cost")),
        sa.CheckConstraint(
            "currency IS NULL OR currency ~ '^[A-Z]{3}$'", name=op.f(f"ck_{REQUESTS}_currency")
        ),
        sa.CheckConstraint("round >= 0", name=op.f(f"ck_{REQUESTS}_round")),
        # A completed request names its disposal record; no other status does.
        sa.CheckConstraint(
            "(status = 'completed') = (disposal_id IS NOT NULL)",
            name=op.f(f"ck_{REQUESTS}_disposal"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f(f"fk_{REQUESTS}_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "asset_id"],
            ["assets.tenant_id", "assets.id"],
            name="fk_asset_disposal_requests_asset",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "requester_id"],
            ["users.tenant_id", "users.id"],
            name="fk_asset_disposal_requests_requester",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "decided_by"],
            ["users.tenant_id", "users.id"],
            name="fk_asset_disposal_requests_decider",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "disposal_id"],
            ["asset_disposals.tenant_id", "asset_disposals.id"],
            name="fk_asset_disposal_requests_disposal",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{REQUESTS}")),
        sa.UniqueConstraint("tenant_id", "id", name="uq_asset_disposal_requests_tenant_id_id"),
    )
    # One open request per asset (D-232): a second one waits until the first is closed.
    op.create_index(
        "uq_asset_disposal_requests_open",
        REQUESTS,
        ["tenant_id", "asset_id"],
        unique=True,
        # nosemgrep: sx.sql-format - _in() quotes the fixed OPEN status codes from this module
        postgresql_where=sa.text(f"{_in('status', OPEN)} AND deleted_at IS NULL"),
    )
    # The asset's requests, newest first (its page's card and history).
    op.create_index(
        "ix_asset_disposal_requests_asset", REQUESTS, ["tenant_id", "asset_id", "created_at"]
    )
    op.create_index(
        "ix_asset_disposal_requests_status", REQUESTS, ["tenant_id", "status", "updated_at"]
    )
    enable_tenant_rls(REQUESTS)
    enable_actor_audit(REQUESTS)
    grant_app(REQUESTS, ("SELECT", "INSERT", "UPDATE"))  # never deleted by the app (rule 6)


def upgrade() -> None:
    """The setting's columns, the product type list and the requests, with their RLS."""
    _settings()
    _types()
    _requests()


_REFUSE_IF_ANY = f"""
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM {REQUESTS})
           OR EXISTS (SELECT 1 FROM {TYPES})
           OR EXISTS (
               SELECT 1 FROM {SETTINGS}
               WHERE disposal_approval_mode <> 'off'
                  OR disposal_approval_owner_first
                  OR disposal_approval_stages <> '[]'::jsonb
           ) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % uses disposal approval (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""  # noqa: S608 - fixed table names, no input


def downgrade() -> None:
    """Drops the tables and the setting's columns only while no tenant uses them."""
    op.execute(_REFUSE_IF_ANY)
    op.drop_table(REQUESTS)
    op.drop_table(TYPES)
    op.drop_constraint(op.f(f"ck_{SETTINGS}_disposal_approval_stages"), SETTINGS, type_="check")
    op.drop_constraint(op.f(f"ck_{SETTINGS}_disposal_approval_mode"), SETTINGS, type_="check")
    op.drop_column(SETTINGS, "disposal_approval_owner_first")
    op.drop_column(SETTINGS, "disposal_approval_stages")
    op.drop_column(SETTINGS, "disposal_approval_mode")
