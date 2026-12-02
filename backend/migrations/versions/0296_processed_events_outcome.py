"""Consumer claims say whether the event was applied or skipped (ADR-055, D-201; lane B), 0296.

Expand only:

- `processed_events.outcome`: `applied` (the default: every existing and every ordinary claim)
  or `skipped_read_only`, an event a consumer declared `Skip` for acknowledged without its
  handler while the tenant's licence was read-only. Never replayed (ADR-055 §7).
- `processed_events.event_type`: kept on skipped claims, so each skipped event's ID, type,
  consumer, tenant and time stay findable for the claims' retention (30 days by default) while
  the system log carries one coalesced line per consumer and hour.

The downgrade stops while any tenant holds a skipped claim (rule 5h: dropping the columns would
turn it into an "applied" one), then drops both. Business tables force RLS, so the check runs
once per tenant with `app.tenant_id` set (0023).

The number is a placeholder (lane numbering comes from the coordinator).

Revision ID: 0296
Revises: 0208
Created: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0296"
# main's head when written; re-pointed onto main's head at its queue turn.
down_revision: str | None = "0208"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

GUARD = """
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM processed_events WHERE outcome <> 'applied') THEN
            RAISE EXCEPTION 'downgrade refused: skipped events are recorded (ADR-055)';
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""


def upgrade() -> None:
    """Two columns; the default fills existing rows without a rewrite (PostgreSQL 11+)."""
    op.add_column(
        "processed_events",
        sa.Column(
            "outcome", sa.String(length=30), server_default=sa.text("'applied'"), nullable=False
        ),
    )
    op.add_column("processed_events", sa.Column("event_type", sa.String(length=200)))
    op.create_check_constraint(
        op.f("ck_processed_events_outcome_code"),
        "processed_events",
        "outcome IN ('applied', 'skipped_read_only')",
    )


def downgrade() -> None:
    """Refused while a skipped claim exists; otherwise drop both columns."""
    op.execute(GUARD)
    op.drop_constraint(op.f("ck_processed_events_outcome_code"), "processed_events")
    op.drop_column("processed_events", "event_type")
    op.drop_column("processed_events", "outcome")
