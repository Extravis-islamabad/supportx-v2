"""Repeated rule failures alert the admins; the run log filters by rule (WP-048a S3, 0231).

REQ-RUL-027: one trigger failing 3 times within an hour tells its admins, at most once an hour.
The alert itself is logged as an `automation_runs` row of the new kind `failure_alert`, which is
also how "once an hour" is decided. A new index serves the per-trigger window count and the run
log filtered to one rule.

No data changes. Routing by site (REQ-ASG-013) reads the existing `group_sites`; the area rights
(REQ-RUL-031) are new permission keys, granted by code to the roles that already hold
`automation.manage`, so no role row is written.

Downgrade: refused while a `failure_alert` run is still kept (30 days); nothing is deleted
(rule 5h). Wait for the retention to remove them, or keep this revision.

Revision ID: 0231
Revises: 0230
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0231"
down_revision: str | None = "0230"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RUNS = "automation_runs"
KINDS = ("business_rule", "routing", "assignment", "trigger", "loop_guard")
INDEX = "ix_automation_runs_tenant_automation_occurred"

GUARD = """
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM automation_runs WHERE kind = 'failure_alert') THEN
            RAISE EXCEPTION 'downgrade refused: tenant % still keeps failing-rule alerts in its'
                ' automation log (kept 30 days); nothing is deleted (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""


def _kinds(kinds: Sequence[str]) -> str:
    return "kind IN (" + ", ".join(f"'{k}'" for k in kinds) + ")"


def upgrade() -> None:
    """The new run kind and the per-rule index."""
    op.drop_constraint(op.f(f"ck_{RUNS}_kind_code"), RUNS, type_="check")
    op.create_check_constraint(
        op.f(f"ck_{RUNS}_kind_code"), RUNS, _kinds((*KINDS, "failure_alert"))
    )
    op.create_index(INDEX, RUNS, ["tenant_id", "automation_id", "occurred_at"])


def downgrade() -> None:
    """Back to before (refused while a failing-rule alert is kept)."""
    op.execute(GUARD)
    op.drop_index(INDEX, table_name=RUNS)
    op.drop_constraint(op.f(f"ck_{RUNS}_kind_code"), RUNS, type_="check")
    op.create_check_constraint(op.f(f"ck_{RUNS}_kind_code"), RUNS, _kinds(KINDS))
