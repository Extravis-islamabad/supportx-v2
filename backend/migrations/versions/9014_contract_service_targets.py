"""Contract service targets (B8, D-229): a response and a resolution target in calendar hours.

PLACEHOLDER NUMBER: booked with the coordinator at its turn (after 9 Jan). Stacked on #1135 (9008)
and #1141 (9035) on a backup branch, so it merges their two heads here; at its turn it is
re-pointed to main's one head and `down_revision` becomes that single revision.

Two nullable integers on `contracts` (lane B's contract-SLA plan §1): `response_target_hours` and
`resolution_target_hours`. NULL means the contract sets no target, and is never read as 0. Each is
1 to 8,760 (a year) when set, and the response target is never longer than the resolution one.

And `vendor_scorecards.service_targets` (a JSONB object, default `{}`): the scorecard's two
measures against those targets, recomputed with each snapshot (plan §4).

Expand only, no data step, no new table (RLS unchanged); no existing CHECK is rewritten. The
snapshot column needs no backfill: the next computation (nightly, or "Recalculate now") fills it,
and `{}` reads as "not computed yet".

**Downgrade:** refused while any tenant has a contract with a target set (rule 5h: values people
entered); else the checks and columns go.

Revision ID: 9014 (placeholder)
Revises: 9008, 9035 (the stacked branch's two heads; re-pointed at its turn)
Created: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "9014"
down_revision: str | Sequence[str] | None = ("9008", "9035")  # PLACEHOLDER: re-pointed at turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "contracts"
SCORECARDS = "vendor_scorecards"
FIELDS = ("response_target_hours", "resolution_target_hours")
TARGET_MAX = 8760

_REFUSE_IF_SET = f"""
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (
            SELECT 1 FROM {TABLE}
            WHERE response_target_hours IS NOT NULL OR resolution_target_hours IS NOT NULL
        ) THEN
            RAISE EXCEPTION
                'downgrade refused: tenant % has contract service targets (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""  # noqa: S608 - a fixed table name, no input


def upgrade() -> None:
    """The two columns, each one's range, and their order."""
    for name in FIELDS:
        op.add_column(TABLE, sa.Column(name, sa.Integer(), nullable=True))
        op.create_check_constraint(
            op.f(f"ck_{TABLE}_{name}_range"),
            TABLE,
            f"{name} IS NULL OR {name} BETWEEN 1 AND {TARGET_MAX}",
        )
    op.create_check_constraint(
        op.f(f"ck_{TABLE}_targets_order"),
        TABLE,
        "response_target_hours IS NULL OR resolution_target_hours IS NULL"
        " OR response_target_hours <= resolution_target_hours",
    )
    op.add_column(
        SCORECARDS,
        sa.Column(
            "service_targets",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.create_check_constraint(
        op.f(f"ck_{SCORECARDS}_service_targets_object"),
        SCORECARDS,
        "jsonb_typeof(service_targets) = 'object'",
    )


def downgrade() -> None:
    """Refused while a target is set (rule 5h); else the checks and columns go."""
    op.execute(_REFUSE_IF_SET)
    # The snapshot measures are derived (recomputed from links and targets), so they just go.
    op.drop_constraint(op.f(f"ck_{SCORECARDS}_service_targets_object"), SCORECARDS, type_="check")
    op.drop_column(SCORECARDS, "service_targets")
    op.drop_constraint(op.f(f"ck_{TABLE}_targets_order"), TABLE, type_="check")
    for name in FIELDS:
        op.drop_constraint(op.f(f"ck_{TABLE}_{name}_range"), TABLE, type_="check")
        op.drop_column(TABLE, name)
