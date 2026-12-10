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

**Licensing entries in the platform audit chain** (ADR-054; lane C's conditions, 2026-12-10):
- `platform_audit_write(action, module, details)`: the chain's lock, hash and insert, moved out of
  0213's `platform_audit_append` with the module as a parameter. Internal: closed to PUBLIC,
  granted to no runtime role; only the two appending definers (same owner) call it.
- `platform_audit_append(code, details)`: the same signature (so 0213's grants are kept), the
  same checks, now writing through it as `identity_access`, so its entries are byte for byte what
  they were.
- `platform_audit_licensing_append(code, details)`: the app role's only way into the chain, for
  four licensing codes with exact, typed detail keys (never free text), as module `licensing`:
  `licensing.licence_imported` (installation_id, licence_id, key_id, expires),
  `licensing.keystore_missing` (installation_id), `licensing.key_mismatch` (installation_id: the
  key Secret holds another key than the one recorded, lane C), `licensing.cluster_changed`
  (installation_id, from_hash, to_hash: salted `h:` hashes, never a raw UID). Callers write
  transitions only.

No data step. Downgrade is refused while an installation exists (rule 5h): dropping it would
unbind a licensed install; it restores 0213's `platform_audit_append` body exactly.

Revision ID: 0238
Revises: 0240 (main's head when drafted; re-pointed at its queue turn)
Created: 2026-12-09
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa
from alembic import op

from migrations.helpers import (
    create_definer_function,
    create_internal_function,
    drop_definer_function,
    make_definer_only,
    replace_function_body,
)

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


def _original_append() -> str:
    """0213's exact `platform_audit_append` body, loaded from that migration (never copied)."""
    path = Path(__file__).with_name("0213_sign_in_address_job.py")
    spec = importlib.util.spec_from_file_location("migration_0213", path)
    if spec is None or spec.loader is None:
        msg = "migration 0213 not found next to 0238"
        raise RuntimeError(msg)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    body: str = module.APPEND
    return body


APPEND_ARGS = "p_action text, p_details jsonb"
LICENSING_SIGNATURE = "platform_audit_licensing_append(text, jsonb)"
WRITE_SIGNATURE = "platform_audit_write(text, text, jsonb)"
TAIL = "    -- One writer at a time on the chain"
CHAIN_ID = "00000000-0000-7000-8000-000000000a54"  # ADR-054's platform chain (0213)

WRITE_BODY = f"""
DECLARE
    chain constant uuid := '{CHAIN_ID}';
    last_seq bigint;
    last_hash bytea;
    new_id uuid := gen_random_uuid();
    at timestamptz := date_trunc('microseconds', clock_timestamp());
    eh bytea;
    ch bytea;
BEGIN
    -- One writer at a time on the chain: the same lock as the tenant chain's audit_seal().
    PERFORM pg_advisory_xact_lock(724118, hashtext(chain::text));
    SELECT p.seq, p.chain_hash INTO last_seq, last_hash
      FROM public.platform_audit_entries p WHERE p.chain_id = chain ORDER BY p.seq DESC LIMIT 1;
    IF last_seq IS NULL THEN
        last_seq := 0;
        last_hash := decode(repeat('00', 32), 'hex');
    END IF;
    eh := public.platform_audit_entry_hash(new_id, at, p_action, 'security', p_module,
                                           'success', 'system', 'platform', p_details);
    ch := sha256(convert_to('sx-audit-v1', 'UTF8') || uuid_send(chain) || int8send(last_seq + 1)
                 || last_hash || eh);
    INSERT INTO public.platform_audit_entries (chain_id, seq, id, occurred_at, action, category,
                                               module, outcome, actor_type, object_type, details,
                                               entry_hash, prev_hash, chain_hash)
    VALUES (chain, last_seq + 1, new_id, at, p_action, 'security', p_module, 'success',
            'system', 'platform', p_details, eh, last_hash, ch);
    RETURN last_seq + 1;
END
"""  # noqa: S608 - fixed names and constants, no input

UUID = "^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
LICENSING_BODY = f"""
DECLARE
    wanted text[];
    k text;
    v jsonb;
BEGIN
    -- Exact key sets per code (lane C: never an extra key, never free text).
    wanted := CASE p_action
        WHEN 'licensing.licence_imported' THEN
            ARRAY['expires', 'installation_id', 'key_id', 'licence_id']
        WHEN 'licensing.keystore_missing' THEN ARRAY['installation_id']
        WHEN 'licensing.key_mismatch' THEN ARRAY['installation_id']
        WHEN 'licensing.cluster_changed' THEN ARRAY['from_hash', 'installation_id', 'to_hash']
        ELSE NULL END;
    IF wanted IS NULL THEN
        RAISE EXCEPTION 'platform audit: unknown licensing code' USING ERRCODE = '22023';
    END IF;
    IF p_details IS NULL OR jsonb_typeof(p_details) <> 'object'
       OR COALESCE((SELECT array_agg(x ORDER BY x) FROM jsonb_object_keys(p_details) x),
                   ARRAY[]::text[]) <> wanted THEN
        RAISE EXCEPTION 'platform audit: details must have exactly the code''s keys'
            USING ERRCODE = '22023';
    END IF;
    FOR k, v IN SELECT * FROM jsonb_each(p_details) LOOP
        IF jsonb_typeof(v) <> 'string' OR NOT (
               (k = 'installation_id' AND (v #>> '{{}}') ~ '{UUID}')
            OR (k = 'licence_id' AND (v #>> '{{}}') ~ '^[A-Z0-9-]{{1,40}}$')
            OR (k = 'key_id' AND (v #>> '{{}}') ~ '^[a-z0-9-]{{1,32}}$')
            OR (k = 'expires' AND (v #>> '{{}}') ~ '^[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}$')
            OR (k IN ('from_hash', 'to_hash') AND (v #>> '{{}}') ~ '^h:[0-9a-f]{{64}}$')
        ) THEN
            RAISE EXCEPTION 'platform audit: value not allowed' USING ERRCODE = '22023';
        END IF;
    END LOOP;
    RETURN public.platform_audit_write(p_action, 'licensing', p_details);
END
"""  # noqa: S608 - fixed names and constants, no input


def _append_through_writer(original: str) -> str:
    """0213's append body with its lock/hash/insert tail replaced by the internal writer."""
    head, sep, _tail = original.partition(TAIL)
    assert sep, "0213's append body changed shape"  # noqa: S101 - a migration-time invariant
    return (
        head
        + "    RETURN public.platform_audit_write(p_action, 'identity_access', p_details);\nEND\n"
    )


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
    create_internal_function(
        "platform_audit_write",
        "p_action text, p_module text, p_details jsonb",
        "bigint",
        WRITE_BODY,
    )
    original = _original_append()
    replace_function_body(
        "platform_audit_append", APPEND_ARGS, "bigint", _append_through_writer(original)
    )
    create_definer_function(
        "platform_audit_licensing_append", APPEND_ARGS, "bigint", LICENSING_BODY,
        language="plpgsql", volatility="VOLATILE",
    )  # fmt: skip


def downgrade() -> None:
    """Refused while an installation exists; else the definers and the table go."""
    op.execute(GUARD)
    replace_function_body("platform_audit_append", APPEND_ARGS, "bigint", _original_append())
    drop_definer_function(LICENSING_SIGNATURE)
    drop_definer_function(WRITE_SIGNATURE)
    drop_definer_function(RECORD_SIGNATURE)
    drop_definer_function(GET_SIGNATURE)
    op.drop_table(TABLE)
