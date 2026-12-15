"""D-224: an SLA update target may take its priority's resolution calendar.

Revision ID: 0245
Revises: 0243 (re-pointed 12-15: D-223's 0244 waits on Haider and does not hold the line)

Haider (2026-12-14, D-224): "An SLA update target with no calendar of its own uses the same
calendar as its priority's resolution target." `sla_policy_targets.source` becomes nullable; NULL
means "same as resolution" and only an update row may hold it. Expand only, no data step:
existing update rows keep their stored source, so no live SLA changes. The downgrade is refused
while any row holds NULL, then restores NOT NULL and the earlier checks.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0245"
down_revision: str | None = "0243"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "sla_policy_targets"
SOURCES = "'site', 'group', 'fixed', 'around_the_clock'"

GUARD = f"""
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM {TABLE} WHERE source IS NULL) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has update targets same as resolution', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""  # noqa: S608 - fixed names, no input


def _check(name: str, condition: str) -> None:
    op.drop_constraint(op.f(f"ck_{TABLE}_{name}"), TABLE, type_="check", if_exists=True)
    op.create_check_constraint(name, TABLE, condition)


def upgrade() -> None:
    """Source nullable for update rows; the checks follow."""
    op.alter_column(TABLE, "source", existing_type=sa.String(20), nullable=True)
    _check("source_code", f"source IS NULL OR source IN ({SOURCES})")
    _check("same_as_resolution", "source IS NOT NULL OR kind = 'update'")
    _check(
        "fixed_calendar", "(source IS NOT DISTINCT FROM 'fixed') = (fixed_calendar_id IS NOT NULL)"
    )


def downgrade() -> None:
    """Refused while a row follows resolution; else NOT NULL and the earlier checks."""
    op.execute(GUARD)
    op.drop_constraint(op.f(f"ck_{TABLE}_same_as_resolution"), TABLE, type_="check")
    _check("source_code", f"source IN ({SOURCES})")
    _check("fixed_calendar", "(source = 'fixed') = (fixed_calendar_id IS NOT NULL)")
    op.alter_column(TABLE, "source", existing_type=sa.String(20), nullable=False)
