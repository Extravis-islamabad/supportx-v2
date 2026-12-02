"""Tenant sign-in addresses by a short job (#579 part 2, D-190) and the platform audit chain (ADR-054).

Every grant, policy and SECURITY DEFINER here goes through migrations/helpers.py (code-owned,
D-168); the bodies below are the functions' logic only.

**The address job's data (D-190, condition 1).** The job logs in as its own role,
`supportx_addresses` (tooling/sql/roles.sql): no BYPASSRLS, no grant on any business table. It
reaches tenant data only through definers (migrator-owned, `search_path` pinned, EXECUTE closed
to PUBLIC):
- **organization's** `organization_sign_in_hosts()`: each tenant's slug and verified domains. It
  reads organization's tables, so organization owns it (the coordinator, 2026-12-01); identity
  only calls it. Hosts and IDs only.
- identity's `sign_in_job_state()`: each tenant's wanted and applied versions, failures, and the
  entries the job registered.
- identity's `sign_in_record(...)`: registers additions (phase `register`, before any Keycloak
  write) or records a run's result (phase `result`): removals, the state, and an outbox event
  from which the worker writes the tenant's own audit entry as the app role.
Each definer names the tenant explicitly in every query: the migrator's maintenance policies would
otherwise show it every tenant's rows (#655's DB run caught exactly that).
Its run table, `sign_in_address_runs`, is for operations only (status, last run): INSERT and
SELECT for the job's role, nothing for the app.

**The platform audit chain (ADR-054).** `platform_audit_entries` and its anchors are platform
tables, not business tables (rule 5a's stated exception): no tenant_id, RLS enabled with no policy
and no grant, so only the owner's definers reach them.
- `platform_audit_append(code, details)`: the only way in, for `supportx_addresses` (the job) and
  `supportx_platform_audit_writer` (the realm Job; nothing else). Closed code list, keys allowed
  per code, closed values for `mode`, `outcome`, `reason` and `source`, a safe alphabet, 2 KiB. It
  computes id, time, seq, entry hash (integrity.py's canonical form, byte for byte), previous and
  chain hash, under the tenant chain's own lock (`audit_seal()`'s advisory lock).
- `platform_audit_head/rows/anchors/store_anchor/purge`: the integrity job's and the CLI's way to
  verify, anchor and purge (supportx_app, EXECUTE only; the app has no verb on the tables).
- The purge keeps max(400 days, the configured retention in `platform_audit_settings`, a
  migrator-owned table no runtime role may write); a setting can only lengthen it.
  It deletes only rows it has just re-verified, never the newest anchored segment, and appends
  `platform_audit.purged` (cut-off, count) to the chain before deleting.
- **organization's** CHECK on `tenants`: the platform chain's reserved ID is never a tenant's.

Revision ID: 0213
Revises: 0205
Created: 2026-11-30
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

from migrations.helpers import (
    create_definer_function,
    drop_definer_function,
    enable_actor_audit,
    enable_tenant_rls,
    grant_app,
    grant_function_execute,
    make_definer_only,
    restrict_table_to_role,
)

revision: str = "0213"
down_revision: str | None = "0212"  # main's head now; re-pointed again at its queue turn
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STATES = "sign_in_address_states"
REGISTRATIONS = "sign_in_address_registrations"
RUNS = "sign_in_address_runs"
ENTRIES = "platform_audit_entries"
ANCHORS = "platform_audit_anchors"
SETTINGS = "platform_audit_settings"
JOB_ROLE = "supportx_addresses"
WRITER_ROLE = "supportx_platform_audit_writer"
APP_ROLE = "supportx_app"
# ADR-054: the platform chain's ID (app/modules/audit/domain/platform.py PLATFORM_CHAIN_ID).
PLATFORM_CHAIN_ID = "00000000-0000-7000-8000-000000000a54"
OUTCOMES = "('pending', 'registered', 'failed', 'refused', 'drift')"
RUN_OUTCOMES = "('unchanged', 'applied', 'refused', 'drift', 'failed')"
# domain/client_addresses.py RUN_REASONS, the closed list the chain accepts (lane B, #655).
RUN_REASONS = (
    "('not_configured', 'another_run', 'drift', 'invalid_value', 'refused_change',"
    " 'keycloak_unreachable', 'keycloak_refused', 'keycloak_invalid_answer', 'db_error',"
    " 'internal_error')"
)
KINDS = "('redirect_uri', 'web_origin')"
FAILING_AFTER = 3  # domain/client_addresses.py FAILING_AFTER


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


# --- organization's: each tenant's hosts (identity_access only calls it) -------------------------

ORGANIZATION_HOSTS = """
DECLARE
    t uuid;
BEGIN
    FOR t IN SELECT audit_tenant_ids() LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        RETURN QUERY
        SELECT t,
               (SELECT x.slug::text FROM tenants x WHERE x.id = t),
               COALESCE((SELECT array_agg(d.host::text ORDER BY d.host)
                           FROM tenant_domains d
                          WHERE d.tenant_id = t AND d.status = 'verified'
                            AND d.deleted_at IS NULL), '{}');
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END
"""

# --- identity_access's: the job's state and its recording --------------------------------------

JOB_STATE = f"""
DECLARE
    t uuid;
BEGIN
    FOR t IN SELECT audit_tenant_ids() LOOP
        PERFORM set_config('app.tenant_id', t::text, true);
        RETURN QUERY
        SELECT t,
               COALESCE((SELECT s.wanted_version FROM {STATES} s WHERE s.tenant_id = t), 1),
               COALESCE((SELECT s.applied_version FROM {STATES} s WHERE s.tenant_id = t), 0),
               COALESCE((SELECT s.failures FROM {STATES} s WHERE s.tenant_id = t), 0),
               COALESCE((SELECT jsonb_object_agg(g.client_id, g.entries)
                           FROM (SELECT r.client_id, jsonb_agg(r.entry ORDER BY r.entry) AS entries
                                   FROM {REGISTRATIONS} r
                                  WHERE r.tenant_id = t AND r.deleted_at IS NULL
                                  GROUP BY r.client_id) g), '{{}}'::jsonb);
    END LOOP;
    PERFORM set_config('app.tenant_id', '', true);
END
"""  # noqa: S608 - fixed names

RECORD = f"""
DECLARE
    item jsonb;
    fails integer;
    ok boolean := p_state = 'registered';
    added text[] := '{{}}';
    removed text[] := '{{}}';
BEGIN
    IF p_phase NOT IN ('register', 'result') THEN
        RAISE EXCEPTION 'sign_in_record: unknown phase' USING ERRCODE = '22023';
    END IF;
    IF p_tenant IS NULL OR p_state NOT IN {OUTCOMES} THEN
        RAISE EXCEPTION 'sign_in_record: bad tenant or state' USING ERRCODE = '22023';
    END IF;
    IF jsonb_typeof(p_added) <> 'array' OR jsonb_typeof(p_removed) <> 'array'
       OR jsonb_array_length(p_added) > 400 OR jsonb_array_length(p_removed) > 400 THEN
        RAISE EXCEPTION 'sign_in_record: entries must be short lists' USING ERRCODE = '22023';
    END IF;
    PERFORM set_config('app.tenant_id', p_tenant::text, true);
    FOR item IN SELECT * FROM jsonb_array_elements(p_added) LOOP
        IF (item->>'kind') NOT IN {KINDS} OR length(item->>'entry') NOT BETWEEN 1 AND 600
           OR length(item->>'host') NOT BETWEEN 1 AND 253 OR length(item->>'client_id') > 255 THEN
            RAISE EXCEPTION 'sign_in_record: bad entry' USING ERRCODE = '22023';
        END IF;
        -- Only this tenant's own hosts (lane C): a verified domain of p_tenant, or its slug under
        -- the installation's base domain.
        IF NOT EXISTS (SELECT 1 FROM tenant_domains d
                        WHERE d.tenant_id = p_tenant AND d.host = item->>'host'
                          AND d.status = 'verified' AND d.deleted_at IS NULL)
           AND NOT EXISTS (SELECT 1 FROM tenants x
                            WHERE x.id = p_tenant AND p_base_domain IS NOT NULL
                              AND p_base_domain <> ''
                              AND item->>'host' = x.slug || '.' || p_base_domain) THEN
            RAISE EXCEPTION 'sign_in_record: not this tenant''s host' USING ERRCODE = '22023';
        END IF;
        INSERT INTO {REGISTRATIONS} (id, tenant_id, client_id, kind, entry, host)
        VALUES (gen_random_uuid(), p_tenant, item->>'client_id', item->>'kind', item->>'entry',
                item->>'host')
        ON CONFLICT (tenant_id, client_id, entry) WHERE deleted_at IS NULL DO NOTHING;
        added := added || (item->>'entry');
    END LOOP;
    IF p_phase = 'register' THEN
        PERFORM set_config('app.tenant_id', '', true);
        RETURN;
    END IF;
    FOR item IN SELECT * FROM jsonb_array_elements(p_removed) LOOP
        UPDATE {REGISTRATIONS} SET deleted_at = now(), updated_at = now(), version = version + 1
         WHERE tenant_id = p_tenant AND client_id = item->>'client_id'
           AND entry = item->>'entry' AND deleted_at IS NULL;
        removed := removed || (item->>'entry');
    END LOOP;
    INSERT INTO {STATES} AS s (tenant_id, wanted_version, applied_version, outcome, failures,
                               last_run_at)
    VALUES (p_tenant, COALESCE(p_wanted, 1), CASE WHEN ok THEN COALESCE(p_wanted, 1) ELSE 0 END,
            p_state, CASE WHEN ok THEN 0 ELSE 1 END, now())
    ON CONFLICT (tenant_id) DO UPDATE SET
        applied_version = CASE WHEN ok THEN GREATEST(s.applied_version, COALESCE(p_wanted, 1))
                               ELSE s.applied_version END,
        outcome = p_state,
        failures = CASE WHEN ok THEN 0 ELSE s.failures + 1 END,
        last_run_at = now(), updated_at = now(), version = s.version + 1
    RETURNING s.failures INTO fails;
    INSERT INTO outbox_events (id, tenant_id, event_type, schema_version, aggregate_type,
                               aggregate_id, envelope)
    VALUES (p_event_id, p_tenant, 'identity_access.sign_in_addresses.changed', 1, 'tenant',
            p_tenant::text,
            jsonb_build_object(
                'event_id', p_event_id, 'event_type', 'identity_access.sign_in_addresses.changed',
                'schema_version', 1, 'tenant_id', p_tenant,
                'actor', jsonb_build_object('type', 'system', 'id', 'identity_access'),
                'occurred_at', to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
                'aggregate_type', 'tenant', 'aggregate_id', p_tenant::text,
                'aggregate_version', NULL, 'correlation_id', NULL, 'causation_id', NULL,
                'traceparent', NULL,
                'payload', jsonb_build_object(
                    'tenant_id', p_tenant, 'state', p_state,
                    'failing', NOT ok AND fails >= {FAILING_AFTER},
                    'added', to_jsonb(added), 'removed', to_jsonb(removed))));
    PERFORM set_config('app.tenant_id', '', true);
END
"""  # noqa: S608 - fixed names

# --- the platform audit chain (ADR-054) ----------------------------------------------------------

# A plain function (no definer, no grant needed): integrity.canonical() in SQL.
CANONICAL = """
CREATE FUNCTION platform_audit_canonical(v jsonb) RETURNS text
LANGUAGE plpgsql IMMUTABLE SET search_path = pg_catalog, public AS $$
DECLARE
    out text;
BEGIN
    -- integrity.canonical(): keys sorted by code point, no whitespace, integers only, UTF-8.
    CASE jsonb_typeof(v)
        WHEN 'object' THEN
            SELECT '{' || COALESCE(string_agg(to_jsonb(k)::text || ':'
                                              || platform_audit_canonical(v -> k),
                                              ',' ORDER BY k COLLATE "C"), '') || '}'
              INTO out FROM jsonb_object_keys(v) AS k;
            RETURN out;
        WHEN 'array' THEN
            SELECT '[' || COALESCE(string_agg(platform_audit_canonical(e), ',' ORDER BY i), '')
                   || ']'
              INTO out FROM jsonb_array_elements(v) WITH ORDINALITY AS a(e, i);
            RETURN out;
        WHEN 'number' THEN
            IF v::text !~ '^-?[0-9]+$' THEN
                RAISE EXCEPTION 'platform audit: integers only' USING ERRCODE = '22023';
            END IF;
            RETURN v::text;
        WHEN 'string' THEN RETURN v::text;
        WHEN 'boolean' THEN RETURN v::text;
        ELSE RETURN 'null';
    END CASE;
END
$$
"""

# A plain function too: integrity.entry_content() and entry_hash() in SQL, from an entry's
# columns, for the append (new rows) and the purge (re-verifying stored rows before deleting).
ENTRY_HASH = f"""
CREATE FUNCTION platform_audit_entry_hash(p_id uuid, p_at timestamptz, p_action text,
                                          p_category text, p_module text, p_outcome text,
                                          p_actor_type text, p_object_type text, p_details jsonb)
RETURNS bytea
LANGUAGE sql IMMUTABLE SET search_path = pg_catalog, public AS $$
    SELECT sha256(convert_to(platform_audit_canonical(jsonb_build_object(
        'id', p_id::text, 'tenant_id', '{PLATFORM_CHAIN_ID}',
        'occurred_at', to_char(p_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
        'action', p_action, 'category', p_category, 'module', p_module, 'outcome', p_outcome,
        'reason_code', NULL, 'actor_type', p_actor_type, 'actor_id', NULL, 'on_behalf_id', NULL,
        'object_type', p_object_type, 'object_id', NULL, 'details', p_details, 'client', NULL,
        'request_id', NULL, 'change_id', NULL, 'personal_commitments', '{{}}'::jsonb)), 'UTF8'))
$$
"""

APPEND = f"""
DECLARE
    chain constant uuid := '{PLATFORM_CHAIN_ID}';
    allowed text[];
    k text;
    v jsonb;
    e jsonb;
    last_seq bigint;
    last_hash bytea;
    new_id uuid := gen_random_uuid();
    at timestamptz := date_trunc('microseconds', clock_timestamp());
    eh bytea;
    ch bytea;
BEGIN
    -- The closed list of codes, and each code's allowed detail keys (ADR-054: codes, counts,
    -- hosts and IDs only; never a secret, a person's data or an exception's text).
    allowed := CASE p_action
        WHEN 'identity.sign_in_addresses_run' THEN
            ARRAY['mode', 'outcome', 'reason', 'tenants', 'added', 'removed', 'complete', 'full',
                  'clients']
        WHEN 'identity.sign_in_client_drift' THEN ARRAY['source', 'client_id', 'keys']
        WHEN 'platform_audit.purged' THEN ARRAY['before', 'count', 'through_seq']
        ELSE NULL END;
    IF allowed IS NULL THEN
        RAISE EXCEPTION 'platform audit: unknown code' USING ERRCODE = '22023';
    END IF;
    IF p_details IS NULL OR jsonb_typeof(p_details) <> 'object'
       OR octet_length(p_details::text) > 2048 THEN
        RAISE EXCEPTION 'platform audit: details must be a small object' USING ERRCODE = '22023';
    END IF;
    FOR k, v IN SELECT * FROM jsonb_each(p_details) LOOP
        IF NOT k = ANY (allowed) THEN
            RAISE EXCEPTION 'platform audit: key not allowed for this code'
                USING ERRCODE = '22023';
        END IF;
        IF jsonb_typeof(v) = 'string' THEN
            IF (v #>> '{{}}') !~ '^[A-Za-z0-9._:/+-]{{0,253}}$' THEN
                RAISE EXCEPTION 'platform audit: value not allowed' USING ERRCODE = '22023';
            END IF;
        ELSIF jsonb_typeof(v) = 'number' THEN
            IF v::text !~ '^[0-9]{{1,9}}$' THEN
                RAISE EXCEPTION 'platform audit: counts only' USING ERRCODE = '22023';
            END IF;
        ELSIF jsonb_typeof(v) = 'array' THEN
            IF jsonb_array_length(v) > 50 THEN
                RAISE EXCEPTION 'platform audit: list too long' USING ERRCODE = '22023';
            END IF;
            FOR e IN SELECT * FROM jsonb_array_elements(v) LOOP
                IF jsonb_typeof(e) <> 'string'
                   OR (e #>> '{{}}') !~ '^[A-Za-z0-9._:/+-]{{1,253}}$' THEN
                    RAISE EXCEPTION 'platform audit: list value not allowed'
                        USING ERRCODE = '22023';
                END IF;
            END LOOP;
        ELSIF jsonb_typeof(v) NOT IN ('boolean', 'null') THEN
            RAISE EXCEPTION 'platform audit: value type not allowed' USING ERRCODE = '22023';
        END IF;
    END LOOP;
    -- Closed values where a key is a code (lane B, #655: a reason is never free text).
    IF p_action = 'identity.sign_in_addresses_run' THEN
        IF p_details ? 'reason' AND (p_details ->> 'reason') NOT IN {RUN_REASONS} THEN
            RAISE EXCEPTION 'platform audit: reason not allowed' USING ERRCODE = '22023';
        END IF;
        IF p_details ? 'mode' AND (p_details ->> 'mode') NOT IN ('deploy', 'cron') THEN
            RAISE EXCEPTION 'platform audit: mode not allowed' USING ERRCODE = '22023';
        END IF;
        IF p_details ? 'outcome' AND (p_details ->> 'outcome') NOT IN {RUN_OUTCOMES} THEN
            RAISE EXCEPTION 'platform audit: outcome not allowed' USING ERRCODE = '22023';
        END IF;
    ELSIF p_details ? 'source'
          AND (p_details ->> 'source') NOT IN ('address_job', 'realm_job') THEN
        RAISE EXCEPTION 'platform audit: source not allowed' USING ERRCODE = '22023';
    END IF;
    -- One writer at a time on the chain: the same lock as the tenant chain's audit_seal().
    PERFORM pg_advisory_xact_lock(724118, hashtext(chain::text));
    SELECT p.seq, p.chain_hash INTO last_seq, last_hash
      FROM {ENTRIES} p WHERE p.chain_id = chain ORDER BY p.seq DESC LIMIT 1;
    IF last_seq IS NULL THEN
        last_seq := 0;
        last_hash := decode(repeat('00', 32), 'hex');
    END IF;
    -- integrity.entry_content() and entry_hash(): the chain ID in place of tenant_id.
    eh := platform_audit_entry_hash(new_id, at, p_action, 'security', 'identity_access',
                                    'success', 'system', 'platform', p_details);
    -- integrity.chain_hash(), as audit_seal() computes it.
    ch := sha256(convert_to('sx-audit-v1', 'UTF8') || uuid_send(chain) || int8send(last_seq + 1)
                 || last_hash || eh);
    INSERT INTO {ENTRIES} (chain_id, seq, id, occurred_at, action, category, module, outcome,
                           actor_type, object_type, details, entry_hash, prev_hash, chain_hash)
    VALUES (chain, last_seq + 1, new_id, at, p_action, 'security', 'identity_access', 'success',
            'system', 'platform', p_details, eh, last_hash, ch);
    RETURN last_seq + 1;
END
"""  # noqa: S608 - fixed names

HEAD = f"""
    SELECT p.seq, p.chain_hash FROM {ENTRIES} p
     WHERE p.chain_id = '{PLATFORM_CHAIN_ID}' ORDER BY p.seq DESC LIMIT 1
"""  # noqa: S608 - fixed names
ROWS = f"""
    SELECT * FROM {ENTRIES} p
     WHERE p.chain_id = '{PLATFORM_CHAIN_ID}' AND p.seq > p_after
     ORDER BY p.seq LIMIT LEAST(GREATEST(p_limit, 1), 5000)
"""  # noqa: S608 - fixed names
ANCHOR_ROWS = f"""
    SELECT * FROM {ANCHORS} a WHERE a.chain_id = '{PLATFORM_CHAIN_ID}' ORDER BY a.seq
"""  # noqa: S608 - fixed names
STORE_ANCHOR = f"""
BEGIN
    -- Only a hash the chain really has at that position may be anchored.
    IF NOT EXISTS (SELECT 1 FROM {ENTRIES} p WHERE p.chain_id = '{PLATFORM_CHAIN_ID}'
                     AND p.seq = p_seq AND p.chain_hash = p_chain_hash) THEN
        RAISE EXCEPTION 'platform audit: no such chain position' USING ERRCODE = '22023';
    END IF;
    INSERT INTO {ANCHORS} (chain_id, seq, chain_hash, created_at, key_id, public_key, signature)
    VALUES ('{PLATFORM_CHAIN_ID}', p_seq, p_chain_hash, p_created_at, p_key_id, p_public_key,
            p_signature)
    ON CONFLICT (chain_id, seq) DO NOTHING;
END
"""  # noqa: S608 - fixed names
# The retention floor (domain/platform.py PLATFORM_RETENTION_DAYS). The purge keeps rows for
# max(400 days, the configured platform retention), the configured value read here from
# `platform_audit_settings` (migrator-owned, no runtime role may write it). A NULL, zero or
# negative setting gives exactly 400: a setting can only ever lengthen the retention, never
# shorten it (the coordinator; lane C, #655).
RETENTION_DAYS = 400
PURGE = f"""
DECLARE
    newest bigint;
    kept_from bigint;
    anchor_hash bytea;
    through bigint;
    gone integer;
    expected_prev bytea;
    r record;
    days integer;
BEGIN
    PERFORM pg_advisory_xact_lock(724118, hashtext('{PLATFORM_CHAIN_ID}'));
    -- max(floor, configured): never below the floor, whatever the setting holds.
    SELECT GREATEST({RETENTION_DAYS}, COALESCE(max(s.retention_days), {RETENTION_DAYS}))
      INTO days FROM {SETTINGS} s;
    days := GREATEST({RETENTION_DAYS}, COALESCE(days, {RETENTION_DAYS}));
    -- Never the newest anchored segment: rows stay from the second newest anchor on, so the
    -- oldest kept row still has an anchor to verify against.
    SELECT a.seq INTO newest FROM {ANCHORS} a WHERE a.chain_id = '{PLATFORM_CHAIN_ID}'
     ORDER BY a.seq DESC LIMIT 1;
    SELECT a.seq, a.chain_hash INTO kept_from, anchor_hash FROM {ANCHORS} a
     WHERE a.chain_id = '{PLATFORM_CHAIN_ID}' AND a.seq < newest ORDER BY a.seq DESC LIMIT 1;
    IF kept_from IS NULL THEN
        RETURN 0;
    END IF;
    -- Below that anchor, and every row up to the cut past the retention (by when stored;
    -- created_at isn't hashed): the cut stops before the oldest row still too young.
    SELECT COALESCE(min(p.seq) - 1, kept_from - 1) INTO through FROM {ENTRIES} p
     WHERE p.chain_id = '{PLATFORM_CHAIN_ID}' AND p.seq < kept_from
       AND p.created_at >= now() - make_interval(days => days);
    IF NOT EXISTS (SELECT 1 FROM {ENTRIES} p
                    WHERE p.chain_id = '{PLATFORM_CHAIN_ID}' AND p.seq <= through) THEN
        RETURN 0;
    END IF;
    -- Only verified rows go: every link from the oldest row up to the anchor is re-checked.
    expected_prev := NULL;
    FOR r IN SELECT * FROM {ENTRIES} p WHERE p.chain_id = '{PLATFORM_CHAIN_ID}'
                AND p.seq <= kept_from ORDER BY p.seq LOOP
        IF (expected_prev IS NOT NULL AND r.prev_hash <> expected_prev)
           OR r.entry_hash <> platform_audit_entry_hash(r.id, r.occurred_at, r.action, r.category,
                                                        r.module, r.outcome, r.actor_type,
                                                        r.object_type, r.details)
           OR r.chain_hash <> sha256(convert_to('sx-audit-v1', 'UTF8')
                                     || uuid_send('{PLATFORM_CHAIN_ID}'::uuid)
                                     || int8send(r.seq) || r.prev_hash || r.entry_hash) THEN
            RAISE EXCEPTION 'platform audit: the chain does not verify; nothing purged'
                USING ERRCODE = '22023';
        END IF;
        expected_prev := r.chain_hash;
    END LOOP;
    IF expected_prev IS DISTINCT FROM anchor_hash THEN
        RAISE EXCEPTION 'platform audit: the anchor does not match; nothing purged'
            USING ERRCODE = '22023';
    END IF;
    SELECT count(*) INTO gone FROM {ENTRIES} p
     WHERE p.chain_id = '{PLATFORM_CHAIN_ID}' AND p.seq <= through;
    -- The purge itself is evidence: on the chain before anything is deleted.
    PERFORM platform_audit_append('platform_audit.purged', jsonb_build_object(
        'before', to_char((now() - make_interval(days => days)) AT TIME ZONE 'UTC',
                          'YYYY-MM-DD'),
        'count', gone, 'through_seq', through));
    DELETE FROM {ENTRIES} p WHERE p.chain_id = '{PLATFORM_CHAIN_ID}' AND p.seq <= through;
    RETURN gone;
END
"""  # noqa: S608 - fixed names

# (name, named arguments, returns, body, language, volatility, grantee): created in this order.
DEFINERS: list[tuple[str, str, str, str, str, str, str]] = [
    (
        "organization_sign_in_hosts", "",
        "TABLE (tenant_id uuid, slug text, verified_hosts text[])",
        ORGANIZATION_HOSTS, "plpgsql", "STABLE", JOB_ROLE,
    ),
    (
        "sign_in_job_state", "",
        ("TABLE (tenant_id uuid, wanted_version bigint, applied_version bigint,"
         " failures integer, registered jsonb)"),
        JOB_STATE, "plpgsql", "STABLE", JOB_ROLE,
    ),
    (
        "sign_in_record",
        ("p_phase text, p_tenant uuid, p_state text, p_wanted bigint, p_added jsonb,"
         " p_removed jsonb, p_event_id uuid, p_base_domain text"),
        "void", RECORD, "plpgsql", "VOLATILE", JOB_ROLE,
    ),
    ("platform_audit_append", "p_action text, p_details jsonb", "bigint", APPEND, "plpgsql",
     "VOLATILE", JOB_ROLE),
    ("platform_audit_head", "", "TABLE (seq bigint, chain_hash bytea)", HEAD, "sql", "STABLE",
     APP_ROLE),
    ("platform_audit_rows", "p_after bigint, p_limit integer", f"SETOF {ENTRIES}", ROWS, "sql",
     "STABLE", APP_ROLE),
    ("platform_audit_anchors", "", f"SETOF {ANCHORS}", ANCHOR_ROWS, "sql", "STABLE", APP_ROLE),
    (
        "platform_audit_store_anchor",
        ("p_seq bigint, p_chain_hash bytea, p_created_at timestamptz, p_key_id text,"
         " p_public_key bytea, p_signature bytea"),
        "void", STORE_ANCHOR, "plpgsql", "VOLATILE", APP_ROLE,
    ),
    ("platform_audit_purge", "", "integer", PURGE, "plpgsql", "VOLATILE", APP_ROLE),
]  # fmt: skip
SIGNATURES = [
    "organization_sign_in_hosts()",
    "sign_in_job_state()",
    "sign_in_record(text, uuid, text, bigint, jsonb, jsonb, uuid, text)",
    "platform_audit_append(text, jsonb)",
    "platform_audit_head()",
    "platform_audit_rows(bigint, integer)",
    "platform_audit_anchors()",
    "platform_audit_store_anchor(bigint, bytea, timestamptz, text, bytea, bytea)",
    "platform_audit_purge()",
]


def upgrade() -> None:
    """The tables, then the functions (all access through migrations/helpers.py)."""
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
    grant_app(STATES, ("SELECT", "INSERT", "UPDATE"))  # the consumer marks; the screen reads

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
    grant_app(REGISTRATIONS, ())  # no app access: only the job's definers touch it

    # The job's run table: operations only (status, last run); the audit is the platform chain.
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
    restrict_table_to_role(RUNS, JOB_ROLE, ("SELECT", "INSERT"))

    op.create_table(
        ENTRIES,
        sa.Column("chain_id", sa.Uuid(), nullable=False),
        sa.Column("seq", sa.BigInteger(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("action", sa.String(length=100), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("module", sa.String(length=64), nullable=False),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("actor_type", sa.String(length=16), nullable=False),
        sa.Column("object_type", sa.String(length=64), nullable=False),
        sa.Column("details", sa.dialects.postgresql.JSONB(), nullable=False),
        sa.Column("entry_hash", sa.LargeBinary(), nullable=False),
        sa.Column("prev_hash", sa.LargeBinary(), nullable=False),
        sa.Column("chain_hash", sa.LargeBinary(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("chain_id", "seq", name=op.f(f"pk_{ENTRIES}")),
        sa.CheckConstraint(f"chain_id = '{PLATFORM_CHAIN_ID}'", name=op.f(f"ck_{ENTRIES}_chain")),
        sa.CheckConstraint("seq >= 1", name=op.f(f"ck_{ENTRIES}_seq")),
        sa.CheckConstraint(
            "octet_length(entry_hash) = 32 AND octet_length(prev_hash) = 32"
            " AND octet_length(chain_hash) = 32",
            name=op.f(f"ck_{ENTRIES}_hashes"),
        ),
    )  # fmt: skip
    op.create_table(
        ANCHORS,
        sa.Column("chain_id", sa.Uuid(), nullable=False),
        sa.Column("seq", sa.BigInteger(), nullable=False),
        sa.Column("chain_hash", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("key_id", sa.String(length=40), nullable=False),
        sa.Column("public_key", sa.LargeBinary(), nullable=False),
        sa.Column("signature", sa.LargeBinary(), nullable=False),
        sa.PrimaryKeyConstraint("chain_id", "seq", name=op.f(f"pk_{ANCHORS}")),
        sa.CheckConstraint(f"chain_id = '{PLATFORM_CHAIN_ID}'", name=op.f(f"ck_{ANCHORS}_chain")),
        sa.CheckConstraint(
            "octet_length(chain_hash) = 32 AND octet_length(public_key) = 32"
            " AND octet_length(signature) = 64",
            name=op.f(f"ck_{ANCHORS}_lengths"),
        ),
    )  # fmt: skip
    # The configured platform retention: one row at most, migrator-owned, no runtime role may
    # read or write it (only the purge definer reads it); no row means the 400-day floor.
    op.create_table(
        SETTINGS,
        sa.Column("singleton", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("retention_days", sa.Integer(), nullable=True),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("singleton", name=op.f(f"pk_{SETTINGS}")),
        sa.CheckConstraint("singleton", name=op.f(f"ck_{SETTINGS}_singleton")),
    )  # fmt: skip
    make_definer_only(ENTRIES)
    make_definer_only(ANCHORS)
    make_definer_only(SETTINGS)
    # organization's (the coordinator, 2026-12-01): the platform chain's ID is never a tenant's.
    op.create_check_constraint(
        op.f("ck_tenants_not_platform_chain"), "tenants", f"id <> '{PLATFORM_CHAIN_ID}'"
    )

    op.execute(CANONICAL)
    op.execute(ENTRY_HASH)
    for name, arguments, returns, body, language, volatility, grantee in DEFINERS:
        create_definer_function(
            name, arguments, returns, body,
            language=language, volatility=volatility, grantee=grantee,
        )  # fmt: skip
    # The realm Job's own role appends drift; nothing else (ADR-054, the coordinator).
    grant_function_execute("platform_audit_append(text, jsonb)", WRITER_ROLE)


def downgrade() -> None:
    """Drop the functions, then the tables and organization's reserved-ID check."""
    for signature in reversed(SIGNATURES):
        drop_definer_function(signature)
    op.execute(
        "DROP FUNCTION platform_audit_entry_hash(uuid, timestamptz, text, text, text, text, text,"
        " text, jsonb)"
    )
    op.execute("DROP FUNCTION platform_audit_canonical(jsonb)")
    op.drop_constraint(op.f("ck_tenants_not_platform_chain"), "tenants", type_="check")
    op.drop_table(SETTINGS)
    op.drop_table(ANCHORS)
    op.drop_table(ENTRIES)
    op.drop_index(f"ix_{RUNS}_mode_created", table_name=RUNS)
    op.drop_table(RUNS)
    op.drop_index(f"uq_{REGISTRATIONS}_live", table_name=REGISTRATIONS)
    op.drop_table(REGISTRATIONS)
    op.drop_table(STATES)
