"""SLA by site, breach reasons, the escalation-message switch, approval pause (WP-048a S1), 0229.

REQ-SLA-007 (SLA side; per-site business rules are post-R1), REQ-SLA-021, REQ-SLA-026,
REQ-SLA-017. Expand only:

- `sla_policies.site_ids` (empty: tenant-wide) and `approval_pauses` (null: the record type's
  default; service requests pause while an approval is pending, others do not).
- `sla_site_modes`: per site, `tenant` (the tenant-wide policies), `own` or `copy` (its own,
  checked first). No row: `tenant`.
- `sla_breach_reasons`: the admin's list, labelled per language, disabled never deleted (old
  records keep theirs).
- `sla_tenant_settings`: ask for a breach reason (off by default) and the escalation-message
  switch (until when, why, who).
- `sla_record_breach_reasons`: the reason given for a record's breach, by whom and when (one
  per record; a report field). The sla module's own table (no column on work_items).

The downgrade stops (rule 5h) while any tenant has site policies, site modes, reasons, a reason
on a record, or the switch on.

Revision ID: 0229
Revises: 0225 (main's head when written; re-pointed at its queue turn)
Created: 2026-12-04
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

revision: str = "0229"
down_revision: str | None = "0209"  # main's head at its queue turn (0224 → 0209 after #641)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MODES = "sla_site_modes"
REASONS = "sla_breach_reasons"
GIVEN = "sla_record_breach_reasons"
SETTINGS = "sla_tenant_settings"


def _stamps() -> list[sa.Column[Any]]:
    return [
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
    ]


def upgrade() -> None:
    """The new columns and tables."""
    op.add_column(
        "sla_policies",
        sa.Column(
            "site_ids",
            postgresql.ARRAY(sa.Uuid()),
            server_default=sa.text("'{}'::uuid[]"),
            nullable=False,
        ),
    )
    op.add_column("sla_policies", sa.Column("approval_pauses", sa.Boolean(), nullable=True))
    op.create_check_constraint(
        op.f("ck_sla_policies_fallback_tenant_wide"),
        "sla_policies",
        "NOT fallback OR cardinality(site_ids) = 0",
    )
    op.create_table(
        MODES,
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=False),
        sa.Column("mode", sa.String(length=10), nullable=False),
        *_stamps(),
        sa.PrimaryKeyConstraint("tenant_id", "site_id", name=op.f(f"pk_{MODES}")),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f(f"fk_{MODES}_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint("mode IN ('tenant', 'own', 'copy')", name=op.f(f"ck_{MODES}_mode_code")),
    )
    enable_tenant_rls(MODES)
    grant_app(MODES, ("SELECT", "INSERT", "UPDATE", "DELETE"))
    enable_actor_audit(MODES)
    op.create_table(
        REASONS,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("labels", postgresql.JSONB(), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("position", sa.Integer(), server_default="0", nullable=False),
        *_stamps(),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{REASONS}")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f(f"uq_{REASONS}_tenant_id_id")),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f(f"fk_{REASONS}_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "jsonb_typeof(labels) = 'object' AND labels ? 'en'",
            name=op.f(f"ck_{REASONS}_labels_english"),
        ),
    )
    op.create_index(op.f(f"ix_{REASONS}_tenant_position"), REASONS, ["tenant_id", "position"])
    enable_tenant_rls(REASONS)
    grant_app(REASONS, ("SELECT", "INSERT", "UPDATE"))  # disabled, never deleted (AC2)
    enable_actor_audit(REASONS)
    op.create_table(
        SETTINGS,
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("ask_breach_reason", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("escalations_paused_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("escalations_pause_reason", sa.String(length=500), nullable=True),
        sa.Column("escalations_paused_by", sa.Uuid(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("version", sa.BigInteger(), server_default="1", nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", name=op.f(f"pk_{SETTINGS}")),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f(f"fk_{SETTINGS}_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        # REQ-SLA-026: switched on with its reason and its end (never open-ended).
        sa.CheckConstraint(
            "(escalations_paused_until IS NULL) = (escalations_pause_reason IS NULL)",
            name=op.f(f"ck_{SETTINGS}_pause_whole"),
        ),
    )
    enable_tenant_rls(SETTINGS)
    grant_app(SETTINGS, ("SELECT", "INSERT", "UPDATE"))
    op.create_table(
        GIVEN,
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("record_type", sa.String(length=30), nullable=False),
        sa.Column("record_id", sa.Uuid(), nullable=False),
        sa.Column("reason_id", sa.Uuid(), nullable=False),
        sa.Column("given_by", sa.Uuid(), nullable=True),
        sa.Column("given_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "record_type", "record_id", name=op.f(f"pk_{GIVEN}")),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f(f"fk_{GIVEN}_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "reason_id"],
            [f"{REASONS}.tenant_id", f"{REASONS}.id"],
            name=op.f(f"fk_{GIVEN}_reason"),
        ),
    )
    op.create_index(op.f(f"ix_{GIVEN}_tenant_reason"), GIVEN, ["tenant_id", "reason_id"])
    enable_tenant_rls(GIVEN)
    grant_app(GIVEN, ("SELECT", "INSERT", "UPDATE"))
    # The reason's ID mirrored on the record for reports (work_items' own column; no foreign key
    # across modules, sla names it).
    op.add_column("work_items", sa.Column("sla_breach_reason_id", sa.Uuid(), nullable=True))


GUARD = """
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM sla_policies WHERE cardinality(site_ids) > 0)
           OR EXISTS (SELECT 1 FROM sla_site_modes)
           OR EXISTS (SELECT 1 FROM sla_breach_reasons)
           OR EXISTS (SELECT 1 FROM sla_record_breach_reasons)
           OR EXISTS (SELECT 1 FROM sla_tenant_settings WHERE escalations_paused_until IS NOT NULL)
        THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has SLA sites, breach reasons or a'
                ' paused escalation switch; dropping them would lose them (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""


def downgrade() -> None:
    """Back to before (stops while anything here is in use)."""
    op.execute(GUARD)
    op.drop_column("work_items", "sla_breach_reason_id")
    op.drop_table(GIVEN)
    op.drop_table(SETTINGS)
    op.drop_table(REASONS)
    op.drop_table(MODES)
    op.drop_constraint(op.f("ck_sla_policies_fallback_tenant_wide"), "sla_policies", type_="check")
    op.drop_column("sla_policies", "approval_pauses")
    op.drop_column("sla_policies", "site_ids")
