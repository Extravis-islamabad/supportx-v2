"""SupportX's own sign-in block of a person (identity_access; D-209, REQ-SEC-012 AC2).

Expand only, no data step. `users` gets:
- `sign_in_blocked_at / sign_in_blocked_by / sign_in_block_reason_text`: "Disable in SupportX now".
  Only the two admin actions write them, never a directory sync, a connector or an import, so a
  block survives a sync that says the account is enabled (D-209).
- `sign_in_block_sessions_pending`: true from the block until its Keycloak sign-outs (sessions
  and offline sessions) are done; the admin sees "sessions are still being ended" meanwhile. The
  block itself never waits on Keycloak: SupportX enforces it from the commit on.
- `sign_in_block_sessions_failed_at`: when a Keycloak sign-out first failed (audited once; the
  retries every few seconds are not audited again), cleared when it succeeds.

The downgrade refuses while any tenant has a blocked person: dropping the columns would let them
sign in again (rule 5h), checked per tenant with app.tenant_id set (users forces RLS).

Revision ID: 0236
Revises: 0234
Created: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0236"
down_revision: str | None = "0234"  # main's head when written (re-pointed at its queue turn)
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

MAX_REASON = 500


def upgrade() -> None:
    """Adds the block's columns, a reason length limit and the whole-or-nothing check."""
    op.add_column("users", sa.Column("sign_in_blocked_at", sa.DateTime(timezone=True)))
    op.add_column("users", sa.Column("sign_in_blocked_by", sa.Uuid()))
    op.add_column("users", sa.Column("sign_in_block_reason_text", sa.Text()))
    op.add_column(
        "users",
        sa.Column(
            "sign_in_block_sessions_pending",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )
    op.add_column(
        "users", sa.Column("sign_in_block_sessions_failed_at", sa.DateTime(timezone=True))
    )
    op.create_check_constraint(
        "sign_in_block_reason_length",
        "users",
        f"char_length(sign_in_block_reason_text) <= {MAX_REASON}",
    )
    # The Keycloak sign-out sweep (every 15 s) reads only the few people still pending.
    op.create_index(
        "ix_users_tenant_sign_in_block_pending",
        "users",
        ["tenant_id"],
        postgresql_where=sa.text("sign_in_block_sessions_pending"),
    )
    # A block has its time and a reason; an unblocked person has neither (by may stay NULL for a
    # block made by the system, never today).
    op.create_check_constraint(
        "sign_in_block_complete",
        "users",
        "(sign_in_blocked_at IS NULL) = (sign_in_block_reason_text IS NULL)",
    )


# Each tenant's rows are visible only with its app.tenant_id set (RLS FORCE).
_REFUSE_IF_ANY = """
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM users WHERE sign_in_blocked_at IS NOT NULL) THEN
            RAISE EXCEPTION
                'downgrade refused: tenant % has a person blocked from signing in (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""


def downgrade() -> None:
    """Drops the columns only while no tenant has a blocked person."""
    op.execute(_REFUSE_IF_ANY)
    op.drop_index("ix_users_tenant_sign_in_block_pending", table_name="users")
    op.drop_constraint(op.f("ck_users_sign_in_block_complete"), "users", type_="check")
    op.drop_constraint(op.f("ck_users_sign_in_block_reason_length"), "users", type_="check")
    for column in (
        "sign_in_block_sessions_failed_at",
        "sign_in_block_sessions_pending",
        "sign_in_block_reason_text",
        "sign_in_blocked_by",
        "sign_in_blocked_at",
    ):
        op.drop_column("users", column)
