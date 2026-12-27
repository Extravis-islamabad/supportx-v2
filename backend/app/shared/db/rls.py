"""Row-level security SQL for tenant isolation (architecture.md §7.2; CLAUDE.md rule a).

Migrations call these through migrations/helpers.py. Each tenant table gets RLS ENABLED and
FORCED (so even the table owner is filtered) and four policies, one per command:

    SELECT  USING      tenant_id = <current tenant>
    INSERT  WITH CHECK tenant_id = <current tenant>
    UPDATE  USING + WITH CHECK (cannot see other rows, cannot move a row to another tenant)
    DELETE  USING

PostgreSQL only allows USING on SELECT/DELETE and only WITH CHECK on INSERT, so "both" applies to
UPDATE, the one command where both matter.

<current tenant> is `NULLIF(current_setting('app.tenant_id', true), '')::uuid`:
- `true` (missing_ok) gives NULL instead of an error when the setting was never defined;
- NULLIF handles a pooled connection where an earlier transaction set it: after that transaction
  ends the value reads as '' (not NULL), and `''::uuid` would raise instead of matching nothing.
NULL never equals anything, so without a tenant every policy is false: zero rows, writes rejected.
"""

import re
from collections.abc import Sequence

APP_ROLE = "supportx_app"
MIGRATOR_ROLE = "supportx_migrator"
RELAY_ROLE = "supportx_relay"  # outbox relay (WP-007, docs/architecture/events.md)
# Reporting (WP-035, ADR-033): NOLOGIN, SELECT only; supportx_app enters it with SET LOCAL ROLE.
REPORT_ROLE = "supportx_report"
# The sign-in address job (D-190): EXECUTE on its own definers, no business-table grant.
ADDRESSES_ROLE = "supportx_addresses"
# The realm Job's role for the platform audit chain (ADR-054): EXECUTE on its append definer only.
PLATFORM_AUDIT_WRITER_ROLE = "supportx_platform_audit_writer"
# Every runtime role tooling/sql/roles.sql makes (never the migrator, which owns everything): the
# roles a restricted table revokes, so nobody but its own grantee keeps a grant (the coordinator).
RUNTIME_ROLES = (APP_ROLE, RELAY_ROLE, REPORT_ROLE, ADDRESSES_ROLE, PLATFORM_AUDIT_WRITER_ROLE)
# Runtime roles a definer may be granted to (each made by tooling/sql/roles.sql); never the owner.
DEFINER_GRANTEES = frozenset({APP_ROLE, ADDRESSES_ROLE, PLATFORM_AUDIT_WRITER_ROLE})
# Roles that reach a table of their own (`role_table_statements`): never the app role.
_TABLE_ROLES = frozenset({ADDRESSES_ROLE})

TENANT_COLUMN = "tenant_id"
CURRENT_TENANT_SQL = "NULLIF(current_setting('app.tenant_id', true), '')::uuid"
APP_DML_PRIVILEGES = ("SELECT", "INSERT", "UPDATE", "DELETE")

_IDENTIFIER = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


def _check(identifier: str) -> str:
    if not _IDENTIFIER.fullmatch(identifier):
        msg = f"unsafe SQL identifier: {identifier!r}"
        raise ValueError(msg)
    return identifier


def tenant_rls_statements(table: str, column: str = TENANT_COLUMN) -> list[str]:
    """SQL that enables, forces and defines the four tenant policies on `table`."""
    t, c = _check(table), _check(column)
    match = f"{c} = {CURRENT_TENANT_SQL}"
    return [
        f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY",
        f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY",
        f"CREATE POLICY {t}_tenant_select ON {t} FOR SELECT USING ({match})",
        f"CREATE POLICY {t}_tenant_insert ON {t} FOR INSERT WITH CHECK ({match})",
        f"CREATE POLICY {t}_tenant_update ON {t} FOR UPDATE USING ({match}) WITH CHECK ({match})",
        f"CREATE POLICY {t}_tenant_delete ON {t} FOR DELETE USING ({match})",
    ]


def platform_rls_statements(table: str, privileges: tuple[str, ...]) -> list[str]:
    """An installation-wide table the app reads and writes for every tenant (no tenant_id).

    RLS enabled and forced, one `USING (true)` policy per privilege for the app role alone (as
    session_key_ids, 0146), then exactly those grants. Only for tables holding **no tenant data**;
    tooling/rls_guard.py must list the table in PLATFORM_TABLES with the same rights. Never DELETE.
    """
    t = _check(table)
    if not privileges or not set(privileges) <= {"SELECT", "INSERT", "UPDATE"}:
        msg = "a platform table takes SELECT, INSERT and UPDATE at most (never DELETE)"
        raise ValueError(msg)
    policy = {
        "SELECT": f"CREATE POLICY {t}_app_select ON {t} FOR SELECT TO {APP_ROLE} USING (true)",
        "INSERT": f"CREATE POLICY {t}_app_insert ON {t} FOR INSERT TO {APP_ROLE} WITH CHECK (true)",
        "UPDATE": (
            f"CREATE POLICY {t}_app_update ON {t} FOR UPDATE TO {APP_ROLE} "
            "USING (true) WITH CHECK (true)"
        ),
    }
    wanted = tuple(p for p in ("SELECT", "INSERT", "UPDATE") if p in privileges)
    return [
        f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY",
        f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY",
        *(policy[p] for p in wanted),
        *app_grant_statements(table, wanted),
    ]


def platform_downgrade_refusal_statements(table: str, condition: str, message: str) -> list[str]:
    """Rule 5h for a platform table's downgrade: refuse while rows match `condition`.

    Its policies name the app role only and RLS is forced, so the migrator (its owner) would see
    no rows and drop data silently: FORCE is lifted first (the downgrade drops the table next; a
    refusal rolls this back with the rest). `condition` and `message` are fixed text, never input.
    """
    t = _check(table)
    if "'" in message or ";" in condition:
        msg = "fixed text only: no quote in the message, no ';' in the condition"
        raise ValueError(msg)
    return [
        f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY",
        (
            f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM {t} WHERE {condition}) THEN "  # noqa: S608 - fixed
            f"RAISE EXCEPTION 'downgrade refused: {message}'; END IF; END $$"
        ),
    ]


def drop_tenant_rls_statements(table: str) -> list[str]:
    """Reverse of `tenant_rls_statements` (for downgrades that keep the table)."""
    t = _check(table)
    return [
        *(
            f"DROP POLICY IF EXISTS {t}_tenant_{op} ON {t}"
            for op in ("select", "insert", "update", "delete")
        ),
        f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY",
        f"ALTER TABLE {t} DISABLE ROW LEVEL SECURITY",
    ]


def app_grant_statements(table: str, privileges: tuple[str, ...] = APP_DML_PRIVILEGES) -> list[str]:
    """Give the application role exactly `privileges` on `table` and nothing else.

    Revoking first removes anything a default-privilege rule granted, notably never TRUNCATE
    (TRUNCATE ignores RLS).
    """
    t = _check(table)
    allowed = {"SELECT", "INSERT", "UPDATE", "DELETE"}
    if not set(privileges) <= allowed:
        msg = f"only {sorted(allowed)} may be granted to {APP_ROLE}"
        raise ValueError(msg)
    statements = [f"REVOKE ALL ON {t} FROM {APP_ROLE}"]
    if privileges:
        statements.append(f"GRANT {', '.join(privileges)} ON {t} TO {APP_ROLE}")
    return statements


def report_grant_statements(table: str) -> list[str]:
    """Let the reporting role read `table` (SELECT only; RLS still filters by tenant)."""
    t = _check(table)
    return [f"REVOKE ALL ON {t} FROM {REPORT_ROLE}", f"GRANT SELECT ON {t} TO {REPORT_ROLE}"]


def report_column_grant_statements(table: str, columns: Sequence[str]) -> list[str]:
    """Let the reporting role read only `columns` of `table` (SELECT; RLS still filters).

    For a table that also holds free text or people's words (an approval's comment): the grant
    is the boundary, so a later report can never read a column nobody granted.
    """
    t = _check(table)
    if not columns:
        msg = "a column grant needs at least one column"
        raise ValueError(msg)
    listed = ", ".join(_check(c) for c in columns)
    return [
        f"REVOKE ALL ON {t} FROM {REPORT_ROLE}",
        f"GRANT SELECT ({listed}) ON {t} TO {REPORT_ROLE}",
    ]


def report_revoke_statements(table: str) -> list[str]:
    """Reverse of `report_grant_statements` (downgrades)."""
    return [f"REVOKE ALL ON {_check(table)} FROM {REPORT_ROLE}"]


# Trigger function (created once by migration 0002) that stamps the acting user from the
# transaction's app.user_id onto created_by/updated_by, and keeps created_by immutable.
ACTOR_AUDIT_FUNCTION = """
CREATE OR REPLACE FUNCTION supportx_stamp_actor() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    actor uuid := NULLIF(current_setting('app.user_id', true), '')::uuid;
BEGIN
    IF TG_OP = 'INSERT' THEN
        NEW.created_by := COALESCE(actor, NEW.created_by);
        NEW.updated_by := COALESCE(actor, NEW.updated_by);
    ELSE
        NEW.created_by := OLD.created_by;
        NEW.updated_by := COALESCE(actor, NEW.updated_by);
    END IF;
    RETURN NEW;
END
$$
"""


def actor_audit_statements(table: str) -> list[str]:
    """Attach the actor trigger to `table` (BEFORE INSERT OR UPDATE, per row)."""
    t = _check(table)
    return [
        (
            f"CREATE TRIGGER {t}_stamp_actor BEFORE INSERT OR UPDATE ON {t} "
            "FOR EACH ROW EXECUTE FUNCTION supportx_stamp_actor()"
        )
    ]


# --- SECURITY DEFINER functions (D-168, #476) -----------------------------------------------------
# The only way a migration creates one. Each is owned by the migrator (the migration runs as it),
# runs with a fixed search_path, is closed to PUBLIC and open to supportx_app alone. The body is
# the caller's; nothing in it may grant, alter roles or switch row-level security (the policy
# guard scans migrations' strings, and these words are refused there).
_SIGNATURE = re.compile(
    r"^[a-z_][a-z0-9_]{0,62}\((?:[a-z_ ]+(?:\[\])?(?:, ?[a-z_ ]+(?:\[\])?)*)?\)$"
)
_VOLATILITY = {"STABLE", "VOLATILE"}
_LANGUAGES = {"sql", "plpgsql"}


def _check_signature(signature: str) -> str:
    if not _SIGNATURE.match(signature):
        msg = f"not a function signature: {signature!r}"
        raise ValueError(msg)
    return signature


def definer_function_statements(  # noqa: PLR0913 - one statement's parts, explicit
    name: str,
    arguments: str,
    returns: str,
    body: str,
    *,
    language: str = "sql",
    volatility: str = "STABLE",
    grantee: str = APP_ROLE,
) -> list[str]:
    """CREATE a migrator-owned SECURITY DEFINER function, closed to PUBLIC, for one runtime role.

    `arguments` are named (`p_subject uuid`); the signature for the grants is derived from
    their types. `grantee` is supportx_app unless named (one of `DEFINER_GRANTEES`, ADR-054).

    **The body must name its tenant in every query.** A definer runs as the migrator, whose
    maintenance policies are `USING (true)`: RLS doesn't narrow it to `app.tenant_id` (#655's
    first DB run found a definer reading every tenant's rows that way).
    """
    if grantee not in DEFINER_GRANTEES:
        msg = f"a definer may be granted only to {sorted(DEFINER_GRANTEES)}"
        raise ValueError(msg)
    if language not in _LANGUAGES or volatility not in _VOLATILITY:
        msg = f"language {language!r} / volatility {volatility!r} not allowed"
        raise ValueError(msg)
    if "$$" in body:
        msg = "the body may not close its own quoting"
        raise ValueError(msg)
    types = ", ".join(
        part.strip().split(" ", 1)[1] for part in arguments.split(",") if part.strip()
    )
    signature = _check_signature(f"{_check(name)}({types})")
    return [
        (
            f"CREATE FUNCTION {_check(name)}({arguments}) RETURNS {returns} "
            f"LANGUAGE {language} {volatility} SECURITY DEFINER "
            f"SET search_path = pg_catalog, public AS $${body}$$"
        ),
        f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC",
        f"GRANT EXECUTE ON FUNCTION {signature} TO {grantee}",
    ]


def internal_function_statements(  # noqa: PLR0913 - one statement's parts, explicit
    name: str,
    arguments: str,
    returns: str,
    body: str,
    *,
    language: str = "plpgsql",
    volatility: str = "VOLATILE",
) -> list[str]:
    """A migrator-owned SECURITY DEFINER function no runtime role may call (WP-013 S2b, 0238).

    Only other definers (owned by the same migrator) call it: closed to PUBLIC, granted to no
    one. Same `search_path` pin and body rules as `definer_function_statements`.
    """
    create, revoke, _grant = definer_function_statements(
        name, arguments, returns, body, language=language, volatility=volatility
    )
    return [create, revoke]


def replace_function_body_statements(  # noqa: PLR0913 - one statement's parts, explicit
    name: str,
    arguments: str,
    returns: str,
    body: str,
    *,
    language: str = "plpgsql",
    volatility: str = "VOLATILE",
) -> list[str]:
    """`CREATE OR REPLACE` an existing definer's body: same signature, so its grants are kept.

    No grant or revoke is issued: the function's ACL stays exactly as it was (lane C, 0238).
    """
    create, _revoke, _grant = definer_function_statements(
        name, arguments, returns, body, language=language, volatility=volatility
    )
    return [create.replace("CREATE FUNCTION ", "CREATE OR REPLACE FUNCTION ", 1)]


def function_grant_statements(signature: str, role: str) -> list[str]:
    """EXECUTE on an existing definer for one more runtime role (one of `DEFINER_GRANTEES`)."""
    if role not in DEFINER_GRANTEES:
        msg = f"EXECUTE may be granted only to {sorted(DEFINER_GRANTEES)}"
        raise ValueError(msg)
    return [f"GRANT EXECUTE ON FUNCTION {_check_signature(signature)} TO {role}"]


def role_table_statements(table: str, role: str, privileges: tuple[str, ...]) -> list[str]:
    """A table one non-app runtime role reaches, and nobody else (D-190: the address job's runs).

    RLS enabled and forced, one policy for that role alone, PUBLIC's and every other runtime
    role's grants revoked. The policy is `USING (true)`: the role sees every row, so this is only
    for tables holding **no tenant data** (no tenant_id, nothing per tenant).
    """
    t = _check(table)
    if role not in _TABLE_ROLES or not privileges or not set(privileges) <= {"SELECT", "INSERT"}:
        msg = f"only SELECT/INSERT for {sorted(_TABLE_ROLES)}"
        raise ValueError(msg)
    return [
        f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY",
        f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY",
        f"CREATE POLICY {t}_{role} ON {t} TO {role} USING (true) WITH CHECK (true)",
        f"REVOKE ALL ON {t} FROM PUBLIC",
        *(f"REVOKE ALL ON {t} FROM {other}" for other in RUNTIME_ROLES if other != role),
        f"GRANT {', '.join(sorted(privileges))} ON {t} TO {role}",
    ]


def definer_only_table_statements(table: str) -> list[str]:
    """A table only its owner's definers reach (ADR-054): RLS on, no policy, no grant at all.

    Enabled but not forced, so the migrator-owned definers can read and write it; no policy, so
    no other role sees a row even if it were ever granted the table.
    """
    t = _check(table)
    return [
        f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY",
        f"REVOKE ALL ON {t} FROM PUBLIC",
        *(f"REVOKE ALL ON {t} FROM {role}" for role in RUNTIME_ROLES),
    ]


def drop_definer_function_statements(signature: str) -> list[str]:
    """Reverse of `definer_function_statements` (downgrades)."""
    return [f"DROP FUNCTION {_check_signature(signature)}"]
