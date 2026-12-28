"""Licence expiry reminders (WP-065 L6; REQ-SAM-019), 0282.

`software_licence_reminders`: one row per reminder due for a licence's period (its expiry date,
its lead time: 60, 30 and 7 days, spec Appendix A), written once (a unique key), so a reminder is
never sent twice and a renewed licence (a new expiry date) starts afresh. Rows are only added
(SELECT, INSERT), as contract reminders are (0261). Expand only, no data step.

Tenant-scoped with RLS forced, through migrations/helpers.py only; every index starts with
tenant_id. The downgrade refuses while any tenant has a reminder (rule 5h).

Revision ID: 0282
Revises: 0269 (main's head at its queue turn, after #988)
Created: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from migrations.helpers import enable_tenant_rls, grant_app

revision: str = "0282"
down_revision: str | None = "0269"  # main's head at its queue turn (12-23, after #988)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LICENCES = "software_licences"
REMINDERS = "software_licence_reminders"


def upgrade() -> None:
    """The reminders sent (or passed over) per licence period."""
    op.create_table(
        REMINDERS,
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("licence_id", sa.Uuid(), nullable=False),
        sa.Column("expires_on", sa.Date(), nullable=False),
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
            ["tenant_id", "licence_id"],
            [f"{LICENCES}.tenant_id", f"{LICENCES}.id"],
            name="fk_software_licence_reminders_licence",
        ),
        sa.PrimaryKeyConstraint("tenant_id", "id", name=op.f(f"pk_{REMINDERS}")),
        sa.UniqueConstraint(
            "tenant_id",
            "licence_id",
            "expires_on",
            "days",
            name="uq_software_licence_reminders_due",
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
        -- tenant_id named too: a migrator that bypasses RLS must still blame the right tenant
        IF EXISTS (SELECT 1 FROM {REMINDERS} WHERE tenant_id = t) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has licence reminders (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""  # noqa: S608 - a fixed table name, no input


def downgrade() -> None:
    """Drops the table only while no tenant has a reminder."""
    op.execute(_REFUSE_IF_ANY)
    op.drop_table(REMINDERS)
