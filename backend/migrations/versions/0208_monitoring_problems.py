"""MonetX problems into incidents (WP-053 S7a), 0208.

- `monitoring_policies`: a connection's rules for making incidents (codes and IDs in `rules`), the
  service account the incidents are made as, and an optional default requester. One live policy
  per connection.
- `monitoring_problems`: one row per (connection, MonetX problem) for life: the last version
  handled, MonetX's state and severity codes, the devices' IDs, the incident's ID and the
  decision code. **Never the problem's title** (MonetX's free text goes to the incident only).
- `monitoring_connections` gains the webhook's signing-secret references (current, and the one
  before it during a rotation, with its end), and the catch-up's cursor and last read.
- `monitoring_webhook_tenant(uuid)`: the one cross-tenant read. A webhook names only its
  connection, so its tenant is looked up by that globally unique ID before any tenant session;
  it returns the tenant ID of a live, enabled connection and nothing else. EXECUTE for the app
  role only, through `migrations/helpers.py` (D-168).

All tenant-scoped with RLS and a cross-tenant test; reversible (the downgrade refuses while any
tenant has a policy or a problem: rule 5h).

Revision ID: 0208
Revises: 0207
Created: 2026-12-01
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.helpers import (
    create_definer_function,
    drop_definer_function,
    enable_tenant_rls,
    grant_app,
)

revision: str = "0208"
down_revision: str | None = "0207"  # main's head at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CONNECTIONS = "monitoring_connections"
POLICIES = "monitoring_policies"
PROBLEMS = "monitoring_problems"
WEBHOOK_TENANT = "monitoring_webhook_tenant"


def _audit_columns() -> list[sa.Column[Any]]:  # Any: the columns mix types (timestamps, UUIDs)
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
    ]  # fmt: skip


def _tenant_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["tenant_id"], ["tenants.id"], name=op.f(f"fk_{table}_tenant_id_tenants"),
        ondelete="RESTRICT",
    )  # fmt: skip


def _connection_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["tenant_id", "connection_id"],
        [f"{CONNECTIONS}.tenant_id", f"{CONNECTIONS}.id"],
        name=f"fk_{table}_connection",
    )


_WEBHOOK_TENANT_BODY = """
DECLARE
    t uuid;
    found uuid;
    own text := current_setting('app.tenant_id', true);
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        SELECT c.tenant_id INTO found FROM monitoring_connections c
        WHERE c.id = p_connection AND c.deleted_at IS NULL AND c.enabled;
        EXIT WHEN found IS NOT NULL;
    END LOOP;
    PERFORM set_config('app.tenant_id', coalesce(own, ''), true);
    RETURN found;
END
"""


def upgrade() -> None:
    """The connection's new columns, the two tables with RLS, and the webhook's tenant lookup."""
    op.add_column(CONNECTIONS, sa.Column("webhook_secret_ref", sa.Uuid(), nullable=True))
    op.add_column(CONNECTIONS, sa.Column("webhook_previous_ref", sa.Uuid(), nullable=True))
    op.add_column(
        CONNECTIONS,
        sa.Column("webhook_previous_until", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(CONNECTIONS, sa.Column("problems_cursor", sa.String(length=200), nullable=True))
    op.add_column(
        CONNECTIONS, sa.Column("problems_read_at", sa.DateTime(timezone=True), nullable=True)
    )

    op.create_table(
        POLICIES,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column(
            "rules", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("service_account_id", sa.Uuid(), nullable=True),
        sa.Column("default_requester_id", sa.Uuid(), nullable=True),
        *_audit_columns(),
        sa.Column("version", sa.BigInteger(), server_default="1", nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "length(name) BETWEEN 1 AND 120", name=op.f(f"ck_{POLICIES}_name_length")
        ),
        _tenant_fk(POLICIES),
        _connection_fk(POLICIES),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{POLICIES}")),
    )
    op.create_index(
        f"uq_{POLICIES}_connection",
        POLICIES,
        ["tenant_id", "connection_id"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    enable_tenant_rls(POLICIES)
    grant_app(POLICIES, ("SELECT", "INSERT", "UPDATE"))  # soft delete only

    op.create_table(
        PROBLEMS,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("external_id", sa.String(length=200), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=20), nullable=False),
        sa.Column("severity", sa.String(length=20), nullable=False),
        sa.Column("category", sa.String(length=60), nullable=True),
        sa.Column(
            "device_ids", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "groups", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False
        ),
        sa.Column("work_item_id", sa.Uuid(), nullable=True),
        sa.Column("decision", sa.String(length=40), nullable=False),
        sa.Column("refusal_code", sa.String(length=60), nullable=True),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=False),
        *_audit_columns(),
        sa.CheckConstraint(
            "state IN ('open', 'updated', 'recovered')", name=op.f(f"ck_{PROBLEMS}_state_code")
        ),
        sa.CheckConstraint(
            "severity IN ('critical', 'major', 'minor', 'warning')",
            name=op.f(f"ck_{PROBLEMS}_severity_code"),
        ),
        sa.CheckConstraint(
            "decision ~ '^[a-z][a-z_]*$'", name=op.f(f"ck_{PROBLEMS}_decision_code")
        ),
        sa.CheckConstraint("version >= 0", name=op.f(f"ck_{PROBLEMS}_version_positive")),
        _tenant_fk(PROBLEMS),
        _connection_fk(PROBLEMS),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{PROBLEMS}")),
    )  # fmt: skip
    op.create_index(
        f"uq_{PROBLEMS}_external",
        PROBLEMS,
        ["tenant_id", "connection_id", "external_id"],
        unique=True,
    )
    op.create_index(
        f"ix_{PROBLEMS}_tenant_seen", PROBLEMS, ["tenant_id", "connection_id", "seen_at"]
    )
    enable_tenant_rls(PROBLEMS)
    grant_app(PROBLEMS, ("SELECT", "INSERT", "UPDATE"))  # one row per problem for life

    # The webhook's tenant, by its connection's globally unique ID: the only cross-tenant read
    # here (a delivery names only its connection). Business tables FORCE RLS, the definer's owner
    # included (0023), so it looks tenant by tenant through the ordinary tenant policies, as 0163's
    # definers do (no policy of its own, nothing widened); the caller's app.tenant_id is put back.
    # It returns one tenant ID only for a live, enabled connection: never its secret, URL or
    # anything else.
    create_definer_function(
        WEBHOOK_TENANT,
        "p_connection uuid",
        "uuid",
        _WEBHOOK_TENANT_BODY,
        language="plpgsql",
        volatility="VOLATILE",  # it sets app.tenant_id while it looks
    )


# Per tenant (business tables force RLS, even for the migrator; see 0023): a tenant's policies and
# problems are never dropped by a downgrade (rule 5h).
_REFUSE_IF_ANY = """
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM monitoring_policies) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has a monitoring policy (rule 5h)', t;
        END IF;
        IF EXISTS (SELECT 1 FROM monitoring_problems) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has monitoring problems (rule 5h)', t;
        END IF;
        IF EXISTS (
            SELECT 1 FROM monitoring_connections
            WHERE webhook_secret_ref IS NOT NULL OR webhook_previous_ref IS NOT NULL
        ) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has a webhook secret (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""


def downgrade() -> None:
    """Drop it all again, only while no tenant has a policy or a problem (rule 5h)."""
    op.execute(_REFUSE_IF_ANY)
    drop_definer_function(f"{WEBHOOK_TENANT}(uuid)")
    op.drop_table(PROBLEMS)
    op.drop_table(POLICIES)
    for column in (
        "problems_read_at",
        "problems_cursor",
        "webhook_previous_until",
        "webhook_previous_ref",
        "webhook_secret_ref",
    ):
        op.drop_column(CONNECTIONS, column)
