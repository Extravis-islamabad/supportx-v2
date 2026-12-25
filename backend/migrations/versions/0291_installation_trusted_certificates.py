"""D-250: the CA certificates every outbound connection of this installation trusts.

`installation_trusted_certificates`: the installation's list (Haider 12-25: installation first;
per-company lists after 30 Jan get their own tenant table). A platform table like
session_key_ids (0146): no tenant_id, RLS enabled and forced with policies naming supportx_app
alone, and tooling/rls_guard.py lists it with exactly the app's rights, SELECT, INSERT and UPDATE,
never DELETE (a removal is a soft delete). Public certificates, so nothing is sealed. One live row
per fingerprint.

**Trusted-certificate entries in the platform audit chain** (ADR-054; D-250 route A, as 0238):
`platform_audit_integrations_append(code, details)`, the app role's only way into the chain for two
codes, with exact, typed detail keys (never free text), written as module `integrations` through
0238's internal `platform_audit_write`: `integrations.trusted_certificate_added` and
`integrations.trusted_certificate_removed`, each with `fingerprint` (the SHA-256, hex pairs and
colons), `not_after` (a date) and `source` (`console` or `operator`). The app still cannot append
any other platform code.

Expand only, no data step. The downgrade drops the table: it holds no business data, and an admin
uploads the certificates again (the operator's `supportx trust apply` keeps Keycloak's copy).

Revision ID: 0291
Revises: 0288 (D-245 part 1, main's head; re-pointed again at its queue turn)
Created: 2026-12-25
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from migrations.helpers import (
    create_definer_function,
    drop_definer_function,
    enable_platform_rls,
    refuse_platform_downgrade_while,
)

revision: str = "0291"
down_revision: str | None = "0288"  # main's head (D-245 part 1); re-pointed again at its turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "installation_trusted_certificates"
APPEND_ARGS = "p_action text, p_details jsonb"
FINGERPRINT = "^([0-9A-F]{2}:){31}[0-9A-F]{2}$"  # into an f-string as a value: single braces
INTEGRATIONS_BODY = f"""
DECLARE
    k text;
    v jsonb;
BEGIN
    IF p_action NOT IN ('integrations.trusted_certificate_added',
                        'integrations.trusted_certificate_removed') THEN
        RAISE EXCEPTION 'platform audit: unknown integrations code' USING ERRCODE = '22023';
    END IF;
    -- Exactly these keys (never an extra one, never free text).
    IF p_details IS NULL OR jsonb_typeof(p_details) <> 'object'
       OR COALESCE((SELECT array_agg(x ORDER BY x) FROM jsonb_object_keys(p_details) x),
                   ARRAY[]::text[]) <> ARRAY['fingerprint', 'not_after', 'source'] THEN
        RAISE EXCEPTION 'platform audit: details must have exactly the code''s keys'
            USING ERRCODE = '22023';
    END IF;
    FOR k, v IN SELECT * FROM jsonb_each(p_details) LOOP
        IF jsonb_typeof(v) <> 'string' OR NOT (
               (k = 'fingerprint' AND (v #>> '{{}}') ~ '{FINGERPRINT}')
            OR (k = 'not_after' AND (v #>> '{{}}') ~ '^[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}$')
            OR (k = 'source' AND (v #>> '{{}}') IN ('console', 'operator'))
        ) THEN
            RAISE EXCEPTION 'platform audit: value not allowed' USING ERRCODE = '22023';
        END IF;
    END LOOP;
    RETURN public.platform_audit_write(p_action, 'integrations', p_details);
END
"""  # noqa: S608 - fixed names and constants, no input


def upgrade() -> None:
    """The table, its live-fingerprint index and its platform policies."""
    op.create_table(
        TABLE,
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("certificate_pem", sa.Text(), nullable=False),
        sa.Column("fingerprint", sa.String(95), nullable=False),
        sa.Column("subject", sa.String(500), nullable=False),
        sa.Column("issuer", sa.String(500), nullable=False),
        sa.Column("not_before", sa.DateTime(timezone=True), nullable=False),
        sa.Column("not_after", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=f"pk_{TABLE}"),
        sa.CheckConstraint(
            "fingerprint ~ '^([0-9A-F]{2}:){31}[0-9A-F]{2}$'", name=f"ck_{TABLE}_fingerprint_format"
        ),
        sa.CheckConstraint("not_after > not_before", name=f"ck_{TABLE}_validity_order"),
    )
    op.create_index(
        "uq_installation_trusted_certificates_live_fingerprint",
        TABLE,
        ["fingerprint"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    enable_platform_rls(TABLE, ("SELECT", "INSERT", "UPDATE"))
    create_definer_function(
        "platform_audit_integrations_append", APPEND_ARGS, "bigint", INTEGRATIONS_BODY,
        language="plpgsql", volatility="VOLATILE",
    )  # fmt: skip


def downgrade() -> None:
    """Drop it and its audit definer, only while no certificate is trusted; otherwise refuse.

    The platform chain's entries stay.
    """
    # Rule 5h (lane A's #1103 review): never drop CA certificates an admin uploaded.
    refuse_platform_downgrade_while(
        TABLE, "deleted_at IS NULL", "trusted CA certificates exist (rule 5h)"
    )
    drop_definer_function(f"platform_audit_integrations_append({APPEND_ARGS})")
    op.drop_table(TABLE)
