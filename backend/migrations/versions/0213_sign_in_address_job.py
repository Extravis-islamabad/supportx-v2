"""Tenant sign-in addresses, registered by a short job (#579 part 2, D-190).

Haider's D-190 (option 2): no long-running Keycloak credential. The consumers worker only marks a
tenant's wanted addresses as changed; a short job (`python -m workers.sign_in_addresses`, a Helm
hook Job plus a CronJob every 2 minutes) registers them on the console and portal clients.

- **sign_in_address_states** (RLS, one row per tenant): the wanted-set version the consumer bumps,
  the version the job last applied, and the outcome the admin domain screen shows (`pending`,
  `registered`, `failed`, `refused`, `drift`), with consecutive failures for the alert.
- **sign_in_address_registrations** (RLS, soft delete): each redirect URI or web origin SupportX
  added for the tenant. Removal touches only these, never an operator's own entry of the same
  shape (lane C's #579 note 2). It moved here from a Keycloak client attribute: the job may
  change no Keycloak key but the two URI lists (D-190 condition b).
- **sign_in_address_runs** (platform, append-only): one row per job run, the run's audit (D-190
  condition c): outcome code, counts, and on a deploy run the clients' settings fingerprints the
  later runs check before writing. No tenant data: hosts are installation configuration.

The job reads tenants with the app role under RLS, one tenant at a time; its one cross-tenant
read is the existing `audit_tenant_ids()` (IDs only). No role here has BYPASSRLS.

Revision ID: 0213
Revises: 0205
Created: 2026-11-30
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

from migrations.helpers import enable_actor_audit, enable_tenant_rls, grant_app

revision: str = "0213"
down_revision: str | None = "0205"  # main's head; re-pointed at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATES = "sign_in_address_states"
REGISTRATIONS = "sign_in_address_registrations"
RUNS = "sign_in_address_runs"
OUTCOMES = "('pending', 'registered', 'failed', 'refused', 'drift')"
RUN_OUTCOMES = "('unchanged', 'applied', 'refused', 'drift', 'failed')"
KINDS = "('redirect_uri', 'web_origin')"


def _audit_columns() -> list[sa.Column[Any]]:  # Any: each column has its own type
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


def upgrade() -> None:
    """The three tables, their RLS and grants."""
    op.create_table(
        STATES,
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("wanted_version", sa.BigInteger(), server_default="1", nullable=False),
        sa.Column("applied_version", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("outcome", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("failures", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        *_audit_columns(),
        sa.Column("version", sa.BigInteger(), server_default="1", nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", name=op.f(f"pk_{STATES}")),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f(f"fk_{STATES}_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(f"outcome IN {OUTCOMES}", name=op.f(f"ck_{STATES}_outcome")),
        sa.CheckConstraint("failures >= 0", name=op.f(f"ck_{STATES}_failures")),
    )  # fmt: skip
    enable_tenant_rls(STATES)
    enable_actor_audit(STATES)
    grant_app(STATES, ("SELECT", "INSERT", "UPDATE"))

    op.create_table(
        REGISTRATIONS,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("client_id", sa.String(length=255), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("entry", sa.String(length=600), nullable=False),
        sa.Column("host", sa.String(length=253), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        *_audit_columns(),
        sa.Column("version", sa.BigInteger(), server_default="1", nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{REGISTRATIONS}")),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f(f"fk_{REGISTRATIONS}_tenant_id_tenants"),
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(f"kind IN {KINDS}", name=op.f(f"ck_{REGISTRATIONS}_kind")),
    )  # fmt: skip
    op.create_index(
        f"uq_{REGISTRATIONS}_live",
        REGISTRATIONS,
        ["tenant_id", "client_id", "entry"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    enable_tenant_rls(REGISTRATIONS)
    enable_actor_audit(REGISTRATIONS)
    grant_app(REGISTRATIONS, ("SELECT", "INSERT", "UPDATE"))  # soft delete only

    op.create_table(
        RUNS,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("mode", sa.String(length=8), nullable=False),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("details", sa.dialects.postgresql.JSONB(), server_default="{}", nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{RUNS}")),
        sa.CheckConstraint(f"outcome IN {RUN_OUTCOMES}", name=op.f(f"ck_{RUNS}_outcome")),
        sa.CheckConstraint("mode IN ('deploy', 'cron')", name=op.f(f"ck_{RUNS}_mode")),
    )  # fmt: skip
    op.create_index(f"ix_{RUNS}_mode_created", RUNS, ["mode", "created_at"])
    # Append-only: a run's record is never changed or removed by the application.
    grant_app(RUNS, ("SELECT", "INSERT"))


def downgrade() -> None:
    """Drop the three tables (nothing else refers to them)."""
    op.drop_index(f"ix_{RUNS}_mode_created", table_name=RUNS)
    op.drop_table(RUNS)
    op.drop_index(f"uq_{REGISTRATIONS}_live", table_name=REGISTRATIONS)
    op.drop_table(REGISTRATIONS)
    op.drop_table(STATES)
