"""D-223: the approval reason for one's own request reached through one's own group.

Revision ID: 0244
Revises: 0245 (re-pointed to main's head; again at its queue turn)

Haider (2026-12-14, D-223): nobody approves their own request (or change or release) through a
support group they belong to. A group whose only members were the record's own side asks its
lead, else the approval administrators, and the row records why: the new route reason
`own_request_via_group`. Expand only: the reason CHECK of `work_item_approvals` is widened (the
pattern of 0196). The downgrade narrows it again, refused while any row still uses the code.
No data step.
"""

import re
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0244"
# Re-pointed to main's head at this PR's migration turn (after #898's 0243).
down_revision: str | None = "0245"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APPROVALS = "work_item_approvals"
REASON_CHECK = "ck_work_item_approvals_reason_code"
ADDED = ("own_request_via_group",)

GUARD = f"""
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM {APPROVALS} WHERE route_reason = 'own_request_via_group') THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has D-223 approvals', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""  # noqa: S608 - fixed names, no input


def _codes_now() -> list[str]:
    definition = op.get_bind().scalar(
        sa.text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = :n"),
        {"n": REASON_CHECK},
    )
    return re.findall(r"'([a-z_]+)'::", str(definition))


def _recheck(codes: Sequence[str]) -> None:
    listed = ", ".join(f"'{c}'" for c in codes)
    op.drop_constraint(op.f(REASON_CHECK), APPROVALS, type_="check")
    op.create_check_constraint(
        op.f(REASON_CHECK), APPROVALS, f"route_reason IS NULL OR route_reason IN ({listed})"
    )


def upgrade() -> None:
    """Widen the reason CHECK with the D-223 code."""
    codes = _codes_now()
    _recheck([*codes, *(c for c in ADDED if c not in codes)])


def downgrade() -> None:
    """Narrow it again, refused while a row still records the D-223 reason."""
    op.execute(GUARD)
    _recheck([c for c in _codes_now() if c not in ADDED])
