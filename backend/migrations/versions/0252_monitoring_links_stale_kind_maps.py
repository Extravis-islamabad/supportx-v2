"""REQ-CMDB-013/014: link staleness and the admin's MonetX kind maps (lane B; lane C's MonetX QA).

Lane C's QA (2026-12-15) found that a link MonetX stopped reporting ended at once: the import
soft-deleted the relationship and hard-deleted its `monitoring_links` row on the first missed
run, so a link that came back became a NEW relationship. Links now follow the devices' rule
(stale after one missed import, ended after three, the same relationship restored when it comes
back), and an admin may map MonetX's device kinds and link kinds onto CI types and relationship
types per connection (REQ-CMDB-013), applied from the next import only.

Expand only:
- `monitoring_links.state` (`seen`, `stale`, `ended`; CHECK), `missed_runs` (>= 0) and
  `last_seen_at`; the app role may now UPDATE a link and no longer DELETE one (as devices). Existing rows take `seen` and 0 from the server defaults: no per-tenant data
  step is needed (a default fills every row whatever RLS says).
- `cmdb_relationships.stale_since`: set while the import last missed the link (null = current).
- `monitoring_connections.device_kinds` and `link_kinds`: JSONB objects (CHECK), default `{}`.
  An empty map means today's built-in map, so an upgrade changes no import.
- `monitoring_devices.pre_end_state_id`, `ended_version` and `seen_again_at` (all null): a
  device MonetX reports again after the import ended its CI restores the state it had, only if
  the CI's history shows no state change after the version the import's end made; else
  `seen_again_at` drives a "Seen in MonetX again since" hint and a person decides. A CI ended before 0252 has no pre-end state: the hint.
  Derived from the import, so dropped on the way down.

No new table (no new RLS). Down is refused while any tenant has a kind map set (rule 5h: the
admin's own data; clear both maps on each MonetX connection first). An ENDED import link's row is
deleted on the way down, per tenant with `app.tenant_id` set: its relationship is already
soft-deleted, and before 0252 the import deleted that row at once, so this is exactly the old
state (only "recognise it if it comes back" is lost). Stale marks are derived and dropped.

Revision ID: 0252
Revises: 0243 (main's head now; re-pointed again at its queue turn)
Created: 2026-12-15
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.helpers import grant_app

revision: str = "0252"
down_revision: str | None = "0243"  # main's head now; re-pointed again at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KIND_MAPS = ("device_kinds", "link_kinds")
DEVICE_COLUMNS = ("pre_end_state_id", "ended_version", "seen_again_at")
GUARD = """
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (
            SELECT 1 FROM monitoring_connections
            WHERE device_kinds <> '{}'::jsonb OR link_kinds <> '{}'::jsonb
        )
        THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has MonetX kind maps (rule 5h)', t;
        END IF;
    END LOOP;
    -- Only after every tenant passed: ended import links go, as the import did before 0252.
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        DELETE FROM monitoring_links WHERE state = 'ended';
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""


def upgrade() -> None:
    """Add the link state, the relationship stale mark and the kind maps."""
    op.add_column(
        "monitoring_links",
        sa.Column("state", sa.String(20), server_default="seen", nullable=False),
    )
    op.add_column(
        "monitoring_links",
        sa.Column("missed_runs", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "monitoring_links", sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_check_constraint(
        "ck_monitoring_links_state_code", "monitoring_links", "state IN ('seen', 'stale', 'ended')"
    )
    op.create_check_constraint(
        "ck_monitoring_links_missed_runs", "monitoring_links", "missed_runs >= 0"
    )
    # A returning device (the coordinator's ruling E, 12-15): what the import ended its CI from
    # and to, so it can put it back only when nobody changed the state since; else the hint.
    op.add_column(
        "monitoring_devices",
        sa.Column("pre_end_state_id", postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column("monitoring_devices", sa.Column("ended_version", sa.Integer(), nullable=True))
    op.add_column(
        "monitoring_devices",
        sa.Column("seen_again_at", sa.DateTime(timezone=True), nullable=True),
    )
    # A link is now updated (its state) and never deleted, like a device (0207's devices grant).
    grant_app("monitoring_links", ("SELECT", "INSERT", "UPDATE"))
    op.add_column(
        "cmdb_relationships",
        sa.Column("stale_since", sa.DateTime(timezone=True), nullable=True),
    )
    for column in KIND_MAPS:
        op.add_column(
            "monitoring_connections",
            sa.Column(
                column,
                postgresql.JSONB(),
                server_default=sa.text("'{}'::jsonb"),
                nullable=False,
            ),
        )
        op.create_check_constraint(
            f"ck_monitoring_connections_{column}_object",
            "monitoring_connections",
            f"jsonb_typeof({column}) = 'object'",
        )


def downgrade() -> None:
    """Refused while a kind map is set; ended link rows go (the old state); drop the rest."""
    op.execute(GUARD)
    for column in KIND_MAPS:
        op.drop_constraint(
            f"ck_monitoring_connections_{column}_object", "monitoring_connections", type_="check"
        )
        op.drop_column("monitoring_connections", column)
    op.drop_column("cmdb_relationships", "stale_since")
    op.drop_constraint("ck_monitoring_links_missed_runs", "monitoring_links", type_="check")
    op.drop_constraint("ck_monitoring_links_state_code", "monitoring_links", type_="check")
    for column in ("last_seen_at", "missed_runs", "state"):
        op.drop_column("monitoring_links", column)
    grant_app("monitoring_links", ("SELECT", "INSERT", "DELETE"))  # 0207's grant
    for column in DEVICE_COLUMNS:
        op.drop_column("monitoring_devices", column)
