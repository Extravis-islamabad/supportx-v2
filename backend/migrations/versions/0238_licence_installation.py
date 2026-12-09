"""The on-prem installation record (WP-013 S2b-1; ADR-057, D-213), 0238.

One row per database: the installation this install was activated as. A platform table, not a
business table (rule 5a's stated exception, as ADR-054's platform audit chain): no tenant_id, RLS
enabled with no policy and no grant, so only its two migrator-owned definers reach it, and the app
role has EXECUTE on them alone. Neither takes tenant input.

- `installation_id`: made once by `activation init` (UUIDv7); never changes. A re-bind after a
  lost keystore keeps it and replaces the public key.
- `public_key`: the installation key's Ed25519 public key (32 bytes); the private key lives only
  in the key Secret, never here.
- `last_seen`: the database's copy of the signed last-seen seal (§13.5); the seal Secret holds the
  other copy, and the later of the two counts.
- `mismatch_since`: when the binding check first failed to verify the cluster (`cluster_unverified`
  grace starts there); cleared when it verifies again.
- `cluster_uid_hash`: the salted hash the licence was activated for (`h:<64 hex>`), for the audit
  of a change; never the raw UID.

Definers:
- `licence_installation_get()`: the row, or nothing before activation.
- `licence_installation_record(...)`: creates the row on `init`, or updates it. It refuses another
  installation ID once one exists (a database belongs to one installation), and checks every
  field's shape.

No data step. Downgrade is refused while an installation exists (rule 5h): dropping it would
unbind a licensed install.

Revision ID: 0238
Revises: 0240 (main's head when drafted; re-pointed at its queue turn)
Created: 2026-12-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from migrations.helpers import create_definer_function, drop_definer_function, make_definer_only

revision: str = "0238"
down_revision: str | None = "0240"  # main's head at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "licence_installation"
SEAL_PREFIX = "lastseen.v1."  # licence-core's clock seal format
HASH = r"^h:[0-9a-f]{64}$"

GET_BODY = f"""
SELECT installation_id, public_key, last_seen, mismatch_since, cluster_uid_hash
  FROM {TABLE}
"""  # noqa: S608 - fixed names

RECORD_BODY = f"""
DECLARE
    existing uuid;
BEGIN
    IF p_installation_id IS NULL OR p_public_key IS NULL OR octet_length(p_public_key) <> 32 THEN
        RAISE EXCEPTION 'licence_installation_record: bad installation or key'
            USING ERRCODE = '22023';
    END IF;
    IF p_last_seen IS NOT NULL
       AND (left(p_last_seen, {len(SEAL_PREFIX)}) <> '{SEAL_PREFIX}' OR length(p_last_seen) > 300) THEN
        RAISE EXCEPTION 'licence_installation_record: bad seal' USING ERRCODE = '22023';
    END IF;
    IF p_cluster_uid_hash IS NOT NULL AND p_cluster_uid_hash !~ '{HASH}' THEN
        RAISE EXCEPTION 'licence_installation_record: bad cluster hash' USING ERRCODE = '22023';
    END IF;
    SELECT installation_id INTO existing FROM {TABLE};
    IF existing IS NULL THEN
        INSERT INTO {TABLE} (installation_id, public_key, last_seen, mismatch_since,
                             cluster_uid_hash)
        VALUES (p_installation_id, p_public_key, p_last_seen, p_mismatch_since,
                p_cluster_uid_hash);
    ELSIF existing <> p_installation_id THEN
        RAISE EXCEPTION 'licence_installation_record: another installation is recorded'
            USING ERRCODE = '23505';
    ELSE
        UPDATE {TABLE}
           SET public_key = p_public_key,
               last_seen = p_last_seen,
               mismatch_since = p_mismatch_since,
               cluster_uid_hash = p_cluster_uid_hash,
               updated_at = now()
         WHERE installation_id = p_installation_id;
    END IF;
END
"""  # noqa: S608 - fixed names

RECORD_ARGS = (
    "p_installation_id uuid, p_public_key bytea, p_last_seen text, "
    "p_mismatch_since timestamptz, p_cluster_uid_hash text"
)
RECORD_SIGNATURE = "licence_installation_record(uuid, bytea, text, timestamptz, text)"
GET_SIGNATURE = "licence_installation_get()"

GUARD = f"""
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM {TABLE}) THEN
        RAISE EXCEPTION 'downgrade refused: an installation is recorded (rule 5h)';
    END IF;
END $$;
"""  # noqa: S608 - fixed names


def upgrade() -> None:
    """The table (definer-only, one row) and its two definers."""
    op.create_table(
        TABLE,
        sa.Column("installation_id", sa.Uuid(), nullable=False),
        sa.Column("public_key", sa.LargeBinary(), nullable=False),
        sa.Column("last_seen", sa.Text(), nullable=True),
        sa.Column("mismatch_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cluster_uid_hash", sa.String(length=66), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("installation_id", name=op.f(f"pk_{TABLE}")),
        sa.CheckConstraint("octet_length(public_key) = 32", name=op.f(f"ck_{TABLE}_public_key")),
        sa.CheckConstraint(
            f"cluster_uid_hash IS NULL OR cluster_uid_hash ~ '{HASH}'",
            name=op.f(f"ck_{TABLE}_cluster_uid_hash"),
        ),
    )  # fmt: skip
    # One installation per database.
    op.create_index(f"uq_{TABLE}_one", TABLE, [sa.text("(true)")], unique=True)
    make_definer_only(TABLE)
    create_definer_function(
        "licence_installation_get",
        "",
        "TABLE (installation_id uuid, public_key bytea, last_seen text, "
        "mismatch_since timestamptz, cluster_uid_hash text)",
        GET_BODY,
    )
    create_definer_function(
        "licence_installation_record",
        RECORD_ARGS,
        "void",
        RECORD_BODY,
        language="plpgsql",
        volatility="VOLATILE",
    )


def downgrade() -> None:
    """Refused while an installation exists; else the definers and the table go."""
    op.execute(GUARD)
    drop_definer_function(RECORD_SIGNATURE)
    drop_definer_function(GET_SIGNATURE)
    op.drop_table(TABLE)
