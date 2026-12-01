"""AI providers and routes (WP-059a S1; REQ-AI-006, 007, 009-016, 023), 0214.

- `ai_providers`: the cloud providers a tenant admin set up (Azure OpenAI, OpenAI, Anthropic,
  Google). The built-in local model is the installation's own and has no row. The key lives in
  integrations' secret store (`secret_ref`), never here (REQ-AI-015).
- `ai_routes`: the tenant's default route (`feature` NULL) and per-feature overrides, each an
  exact model with its previous one for rollback and an optional fallback. A NULL provider is
  the built-in local model.
- `ai_settings.local_only` (REQ-AI-016) and, on `ai_calls`, the provider row that served, the
  target that failed first when a fallback served, and calls on the tenant's own key.

All tenant-scoped with RLS; soft delete for providers. Reversible; no data step.

Revision ID: 0214
Revises: 0207 (re-pointed to main's head at its queue turn)
Created: 2026-12-01
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from migrations.helpers import enable_tenant_rls, grant_app

revision: str = "0214"
down_revision: str | None = "0207"  # re-pointed to main's head at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PROVIDERS = "ai_providers"
ROUTES = "ai_routes"
TYPES = "('azure_openai', 'openai', 'anthropic', 'google')"
HEALTH = "('untested', 'ready', 'unhealthy')"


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


def upgrade() -> None:
    """The two tables with RLS, then the new columns."""
    op.create_table(
        PROVIDERS,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("type", sa.String(length=20), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("endpoint", sa.String(length=500), nullable=True),
        sa.Column("region", sa.String(length=60), nullable=True),
        sa.Column("deployment", sa.String(length=120), nullable=True),
        sa.Column("allowed_models", postgresql.ARRAY(sa.String(length=120)), nullable=False),
        sa.Column("secret_ref", sa.Uuid(), nullable=True),
        sa.Column("byok", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("no_training", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("zero_retention", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("terms_confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("terms_confirmed_by", sa.Uuid(), nullable=True),
        sa.Column("health", sa.String(length=10), server_default="untested", nullable=False),
        sa.Column("health_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("health_failure_code", sa.String(length=60), nullable=True),
        *_audit_columns(),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(f"type IN {TYPES}", name=op.f(f"ck_{PROVIDERS}_type_code")),
        sa.CheckConstraint(f"health IN {HEALTH}", name=op.f(f"ck_{PROVIDERS}_health_code")),
        sa.CheckConstraint(
            "length(name) BETWEEN 1 AND 120", name=op.f(f"ck_{PROVIDERS}_name_length")
        ),
        sa.CheckConstraint(
            "cardinality(allowed_models) BETWEEN 1 AND 20",
            name=op.f(f"ck_{PROVIDERS}_models_count"),
        ),
        _tenant_fk(PROVIDERS),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{PROVIDERS}")),
        sa.UniqueConstraint("tenant_id", "id", name=op.f(f"uq_{PROVIDERS}_tenant_id")),
    )
    op.create_index(
        f"uq_{PROVIDERS}_name",
        PROVIDERS,
        ["tenant_id", sa.text("lower(name)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    enable_tenant_rls(PROVIDERS)
    grant_app(PROVIDERS, ("SELECT", "INSERT", "UPDATE"))  # soft delete only

    op.create_table(
        ROUTES,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("feature", sa.String(length=40), nullable=True),
        sa.Column("provider_id", sa.Uuid(), nullable=True),
        sa.Column("model", sa.String(length=120), nullable=False),
        sa.Column("previous_model", sa.String(length=120), nullable=True),
        sa.Column("fallback_provider_id", sa.Uuid(), nullable=True),
        sa.Column("fallback_model", sa.String(length=120), nullable=True),
        *_audit_columns(),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.CheckConstraint(
            "fallback_model IS NOT NULL OR fallback_provider_id IS NULL",
            name=op.f(f"ck_{ROUTES}_fallback_whole"),
        ),
        _tenant_fk(ROUTES),
        sa.ForeignKeyConstraint(
            ["tenant_id", "provider_id"],
            [f"{PROVIDERS}.tenant_id", f"{PROVIDERS}.id"],
            name="fk_ai_routes_provider",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "fallback_provider_id"],
            [f"{PROVIDERS}.tenant_id", f"{PROVIDERS}.id"],
            name="fk_ai_routes_fallback_provider",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{ROUTES}")),
    )
    op.create_index(
        "uq_ai_routes_default",
        ROUTES,
        ["tenant_id"],
        unique=True,
        postgresql_where=sa.text("feature IS NULL"),
    )
    op.create_index(
        "uq_ai_routes_feature",
        ROUTES,
        ["tenant_id", "feature"],
        unique=True,
        postgresql_where=sa.text("feature IS NOT NULL"),
    )
    enable_tenant_rls(ROUTES)
    grant_app(ROUTES, ("SELECT", "INSERT", "UPDATE", "DELETE"))  # removing an override

    op.add_column(
        "ai_settings",
        sa.Column("local_only", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column("ai_calls", sa.Column("provider_id", sa.Uuid(), nullable=True))
    op.add_column("ai_calls", sa.Column("fallback_from", sa.String(length=160), nullable=True))
    op.add_column(
        "ai_calls",
        sa.Column("byok", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


# Per tenant (business tables force RLS, even for the migrator; see 0023): a tenant's providers
# and routes are never dropped by a downgrade (rule 5h).
_REFUSE_IF_ANY = """
DO $$
DECLARE t uuid;
BEGIN
    FOR t IN SELECT id FROM tenants LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        IF EXISTS (SELECT 1 FROM ai_providers) OR EXISTS (SELECT 1 FROM ai_routes) THEN
            RAISE EXCEPTION 'downgrade refused: tenant % has AI providers or routes (rule 5h)', t;
        END IF;
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END $$;
"""


def downgrade() -> None:
    """Drop it all again, only while no tenant has a provider or route (rule 5h)."""
    op.execute(_REFUSE_IF_ANY)
    op.drop_column("ai_calls", "byok")
    op.drop_column("ai_calls", "fallback_from")
    op.drop_column("ai_calls", "provider_id")
    op.drop_column("ai_settings", "local_only")
    op.drop_table(ROUTES)
    op.drop_table(PROVIDERS)
