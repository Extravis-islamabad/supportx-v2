"""SLA on record changes (WP-048a S2), 0230: which source wins for requests, and its record.

REQ-SLA-008: `sla_settings.item_policy_wins` (per record type; true by default, Appendix A: the
catalog item's SLA if it has one, else conditions) and `sla_applications.chosen_by` (which source
chose the policy: catalog_item, conditions or default), shown on the record's SLA panel. REQ-SLA-030: `sla_settings.merge_takes_strictest` (false by
default: a merge leaves the survivor's due dates as they are). REQ-SLA-031: `sla_reapply_jobs`,
the admin's "re-apply this policy's new version to open records" as a queued job (the records
frozen when asked, progress counts, done when finished). Expand
only; the downgrade drops the columns (no data a person entered: a setting back to its default
and a derived marker), but stops while any record type's setting was changed (rule 5h).

Revision ID: 0230
Revises: 0236 (main's head at its queue turn; written on 0229)
Created: 2026-12-05
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

revision: str = "0230"
down_revision: str | None = "0236"  # main's head at its queue turn (0229 → 0236)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CHOSEN = ("catalog_item", "conditions", "default")
JOBS = "sla_reapply_jobs"
JOB_STATUSES = ("queued", "running", "done", "failed")
# Why a job failed (lane B #757): the asking admin lost sla.manage or left, or an error.
JOB_FAILURES = ("rights_lost", "read_only", "error")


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


GUARD = """
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM sla_settings WHERE NOT item_policy_wins OR merge_takes_strictest)
        THEN
            RAISE EXCEPTION 'downgrade refused: tenant % changed an S2 SLA setting;'
                ' dropping it would change which SLA or due date applies (rule 5h)', t;
        END IF;
        -- A re-apply an admin asked for and that has not finished is never dropped silently
        -- (lane C, #757): let it finish, or wait for it, first.
        IF EXISTS (SELECT 1 FROM sla_reapply_jobs WHERE status IN ('queued', 'running'))
        THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has an SLA re-apply job not finished', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""


def upgrade() -> None:
    """The setting and the marker."""
    op.add_column(
        "sla_settings",
        sa.Column("item_policy_wins", sa.Boolean(), server_default="true", nullable=False),
    )
    op.add_column(
        "sla_settings",
        sa.Column("merge_takes_strictest", sa.Boolean(), server_default="false", nullable=False),
    )
    # REQ-SLA-018: paused business time, stamped by the SLA (0 for records until their next save).
    op.add_column(
        "work_items",
        sa.Column("sla_paused_seconds", sa.BigInteger(), server_default="0", nullable=False),
    )
    op.add_column("sla_applications", sa.Column("chosen_by", sa.String(length=20), nullable=True))
    op.create_check_constraint(
        op.f("ck_sla_applications_chosen_by_code"),
        "sla_applications",
        "chosen_by IS NULL OR chosen_by IN (" + ", ".join(f"'{c}'" for c in CHOSEN) + ")",
    )
    op.create_table(
        JOBS,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("record_type", sa.String(length=40), nullable=False),
        sa.Column("policy_id", sa.Uuid(), nullable=False),
        sa.Column("policy_version", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(length=10), server_default="queued", nullable=False),
        sa.Column("record_ids", postgresql.ARRAY(sa.Uuid()), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("processed", sa.Integer(), server_default="0", nullable=False),
        sa.Column("done_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("skipped_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failure_code", sa.String(length=20), nullable=True),
        *_stamps(),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{JOBS}")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f(f"uq_{JOBS}_tenant_id_id")),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f(f"fk_{JOBS}_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "policy_id"],
            ["sla_policies.tenant_id", "sla_policies.id"],
            name="fk_sla_reapply_jobs_policy",
        ),
        sa.CheckConstraint(
            "status IN (" + ", ".join(f"'{c}'" for c in JOB_STATUSES) + ")",
            name=op.f(f"ck_{JOBS}_status_code"),
        ),
        sa.CheckConstraint("processed <= total", name=op.f(f"ck_{JOBS}_progress")),
        sa.CheckConstraint(
            "failure_code IS NULL OR failure_code IN ("
            + ", ".join(f"'{c}'" for c in JOB_FAILURES)
            + ")",
            name=op.f(f"ck_{JOBS}_failure_code"),
        ),
    )
    op.create_index(op.f(f"ix_{JOBS}_tenant_status"), JOBS, ["tenant_id", "status", "created_at"])
    enable_tenant_rls(JOBS)
    grant_app(JOBS, ("SELECT", "INSERT", "UPDATE"))  # a job is kept as the record of what ran
    enable_actor_audit(JOBS)


def downgrade() -> None:
    """Back to before (stops while a tenant uses an S2 switch or a re-apply has not finished)."""
    op.execute(GUARD)
    op.drop_table(JOBS)  # the record of re-applies run; their effect stays on the records
    op.drop_constraint(
        op.f("ck_sla_applications_chosen_by_code"), "sla_applications", type_="check"
    )
    op.drop_column("sla_applications", "chosen_by")
    op.drop_column("work_items", "sla_paused_seconds")  # derived from the clocks, restamped
    op.drop_column("sla_settings", "merge_takes_strictest")
    op.drop_column("sla_settings", "item_policy_wins")
