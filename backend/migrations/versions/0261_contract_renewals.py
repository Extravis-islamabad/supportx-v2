"""Contract renewal reminders and renewals (WP-065 B4; REQ-CON-006..008, D-230), 0261.

Expand only, no data step (existing contracts keep the defaults: reminders at 90, 60, 30 and 7
days to the owner, no auto-renewal):
- contracts:
  - `reminder_days` (NULL: the default 90/60/30/7; else whole days, positive, distinct, at
    most 10, each at most ten years);
  - `notify_ids`: up to 10 people told besides the owner;
  - `auto_renew` and `renew_months` (1..120, set when auto-renewing);
  - `renewed_from_id`: the period this one renews (same-tenant foreign key), so a contract's
    periods form a chain (REQ-CON-007).
- `contract_reminders`: one row per reminder due for a period (its end date, its lead time),
  written once (a unique key), so a reminder is never sent twice and a renewed period starts
  afresh. Rows are only added (SELECT, INSERT).

Every table is tenant-scoped with RLS forced, through migrations/helpers.py only; every index
starts with tenant_id. The downgrade refuses while any tenant has a renewal, an auto-renewing
contract or a sent reminder (rule 5h).

Revision ID: 0261
Revises: 0246 (main's head today; re-pointed at its queue turn)
Created: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.helpers import enable_tenant_rls, grant_app

revision: str = "0261"
down_revision: str | None = "0246"  # re-pointed to main's head at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CONTRACTS = "contracts"
REMINDERS = "contract_reminders"
CHECKS = (
    (
        "reminder_days_valid",
        (
            "reminder_days IS NULL OR (cardinality(reminder_days) BETWEEN 1 AND 10"
            " AND 0 < ALL(reminder_days) AND 3650 >= ALL(reminder_days))"
        ),
    ),
    ("notify_ids_count", "cardinality(notify_ids) <= 10"),
    (
        "auto_renew_months",
        (
            "(NOT auto_renew OR renew_months IS NOT NULL)"
            " AND (renew_months IS NULL OR renew_months BETWEEN 1 AND 120)"
        ),
    ),
    ("not_own_renewal", "renewed_from_id IS DISTINCT FROM id"),
)


def upgrade() -> None:
    """The renewal columns on contracts and the reminders sent."""
    op.add_column(CONTRACTS, sa.Column("reminder_days", postgresql.ARRAY(sa.Integer())))
    op.add_column(
        CONTRACTS,
        sa.Column(
            "notify_ids",
            postgresql.ARRAY(sa.Uuid()),
            server_default=sa.text("'{}'::uuid[]"),
            nullable=False,
        ),
    )
    op.add_column(
        CONTRACTS, sa.Column("auto_renew", sa.Boolean(), server_default="false", nullable=False)
    )
    op.add_column(CONTRACTS, sa.Column("renew_months", sa.Integer()))
    op.add_column(CONTRACTS, sa.Column("renewed_from_id", sa.Uuid()))
    op.create_foreign_key(
        "fk_contracts_renewed_from",
        CONTRACTS,
        CONTRACTS,
        ["tenant_id", "renewed_from_id"],
        ["tenant_id", "id"],
    )
    for name, condition in CHECKS:
        op.create_check_constraint(name, CONTRACTS, condition)
    op.create_index("ix_contracts_tenant_renewed_from", CONTRACTS, ["tenant_id", "renewed_from_id"])

    op.create_table(
        REMINDERS,
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("contract_id", sa.Uuid(), nullable=False),
        sa.Column("ends_on", sa.Date(), nullable=False),
        sa.Column("days", sa.Integer(), nullable=False),
        sa.Column("sent", sa.Boolean(), server_default="true", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("days > 0", name=op.f(f"ck_{REMINDERS}_days_positive")),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f(f"fk_{REMINDERS}_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "contract_id"],
            [f"{CONTRACTS}.tenant_id", f"{CONTRACTS}.id"],
            name="fk_contract_reminders_contract",
        ),
        sa.PrimaryKeyConstraint("tenant_id", "id", name=op.f(f"pk_{REMINDERS}")),
        sa.UniqueConstraint(
            "tenant_id", "contract_id", "ends_on", "days", name="uq_contract_reminders_due"
        ),
    )
    enable_tenant_rls(REMINDERS)
    grant_app(REMINDERS, ("SELECT", "INSERT"))  # written once, never changed


_REFUSE_IF_ANY = f"""
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM {REMINDERS})
           OR EXISTS (SELECT 1 FROM {CONTRACTS}
                      WHERE renewed_from_id IS NOT NULL OR auto_renew
                         OR reminder_days IS NOT NULL OR cardinality(notify_ids) > 0) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has contract renewals (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""  # noqa: S608 - fixed table names, no input


def downgrade() -> None:
    """Drops the additions only while no tenant uses them."""
    op.execute(_REFUSE_IF_ANY)
    op.drop_table(REMINDERS)
    op.drop_index("ix_contracts_tenant_renewed_from", table_name=CONTRACTS)
    for name, _ in reversed(CHECKS):
        op.drop_constraint(op.f(f"ck_{CONTRACTS}_{name}"), CONTRACTS, type_="check")
    op.drop_constraint("fk_contracts_renewed_from", CONTRACTS, type_="foreignkey")
    for column in ("renewed_from_id", "renew_months", "auto_renew", "notify_ids", "reminder_days"):
        op.drop_column(CONTRACTS, column)
