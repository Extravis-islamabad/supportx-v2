"""Tenant-isolation guard: inspects a real, migrated database and lists every violation (WP-005).

Run by the test suite after migrations (CI) and on demand: `make db-guard` (dev database).

For every table in the `public` schema:

  tenant-scoped (default)  - has `tenant_id uuid NOT NULL`
                           - RLS enabled AND forced
                           - policies cover SELECT, INSERT, UPDATE and DELETE, each comparing
                             with `app.tenant_id`, and no policy is unconditionally true
                           - every multi-column index starts with tenant_id
  platform (allowlisted)   - RLS enabled AND forced; app privileges exactly as listed
  any table                - supportx_app owns nothing and never has TRUNCATE, REFERENCES or
                             TRIGGER (TRUNCATE ignores RLS)
                           - supportx_relay has exactly the rights in RELAY_PRIVILEGES (table and
                             column level) and nothing on any other table
  cross-tenant policies    - a policy that is not tenant-restricted is allowed only if it is in
                             CROSS_TENANT_POLICIES and applies to exactly that role (never PUBLIC,
                             never supportx_app)

                           - supportx_report (WP-035, ADR-033) has at most SELECT, and only on
                             tenant-scoped tables (never a platform table, never a write)

Also: supportx_app, supportx_relay and supportx_report are not superusers and have no BYPASSRLS.

Adding to PLATFORM_TABLES or CROSS_TENANT_POLICIES needs a reason and a reviewer: it removes a
table (or a role's view of it) from tenant isolation.
"""

import asyncio
import sys
from dataclasses import dataclass, field

import asyncpg

from app.core.config import Settings
from app.shared.db.rls import (
    ADDRESSES_ROLE,
    APP_ROLE,
    MIGRATOR_ROLE,
    PLATFORM_AUDIT_WRITER_ROLE,
    RELAY_ROLE,
    REPORT_ROLE,
)

SCHEMA = "public"
# Tables that are deliberately not tenant-scoped, with what the app may do on them.
PLATFORM_TABLES: dict[str, tuple[frozenset[str], str]] = {
    "tenants": (
        frozenset({"SELECT"}),
        "The tenant registry itself: id IS the tenant. RLS lets the app read only its own row.",
    ),
    "tenant_subscriptions": (
        frozenset({"SELECT"}),
        (
            "Control-plane plan per tenant (WP-009): the app reads only its own row and can "
            "never change what a tenant is entitled to."
        ),
    ),
    "session_key_ids": (
        frozenset({"SELECT", "INSERT", "UPDATE"}),
        (
            "The installation's sign-in key IDs (D-162, ADR-048, migration 0146): one ring per "
            "installation, so no tenant owns a row. IDs and dates only, never key material; "
            "start-up records new IDs and retires missing ones, and nothing ever deletes one."
        ),
    ),
    "session_key_events": (
        frozenset({"SELECT", "INSERT", "UPDATE"}),
        (
            "Claimed changes of the installation's sign-in key ring (D-162, migration 0146), "
            "waiting to be written into each tenant's audit log; IDs and counts only, the "
            "announcer marks them done. Per-tenant progress lives in session_key_announcements."
        ),
    ),
    "installation_trusted_certificates": (
        frozenset({"SELECT", "INSERT", "UPDATE"}),
        (
            "The CA certificates every outbound connection of the installation trusts (D-250, "
            "migration 0291): the installation's list, so no tenant owns a row. Public "
            "certificates only; home-organisation admins and the operator add or remove them "
            "(audited), a removal is a soft delete, and nothing ever deletes a row."
        ),
    ),
    "sign_in_import_cursor": (
        frozenset({"SELECT", "INSERT", "UPDATE"}),
        (
            "How far the Keycloak sign-in events import got, per realm (WP-057 S1a, migration "
            "0151): Keycloak's events are the realm's, so no tenant owns the cursor. A realm name "
            "and a time only; the events themselves go into each tenant's own sign_in_events."
        ),
    ),
}
# Reached only through their owner's SECURITY DEFINER functions (ADR-054, the platform audit chain):
# RLS enabled but not forced (the owner's definers must reach them), no policy at all, and no
# grant to any runtime role. Not business tables, so no tenant_id (rule 5a's stated exception).
DEFINER_ONLY_TABLES: dict[str, str] = {
    "platform_audit_entries": "The platform audit chain (ADR-054): append and read by definers.",
    "platform_audit_anchors": "The platform chain's signed anchors (ADR-054): by definers.",
    "platform_audit_settings": "The platform retention the purge definer reads (ADR-054).",
    "licence_installation": (
        "The on-prem installation this database was activated as (WP-013 S2b, D-213; 0238): one "
        "row, no tenant owns it; read and written by licensing's two definers."
    ),
    "licence_state": (
        "The on-prem licence state (WP-013 S2b-3; 0242): the accepted licence and the last "
        "decision, one row, no tenant owns it; read and written by licensing's three definers."
    ),
}
# Reached by one named runtime role only, never the app: (role, its privileges, why).
ROLE_TABLES: dict[str, tuple[str, frozenset[str], str]] = {
    "sign_in_address_runs": (
        ADDRESSES_ROLE,
        frozenset({"SELECT", "INSERT"}),
        "The sign-in address job's own run records (D-190, 0213): operations only.",
    ),
}
# Not application data at all: never reachable by supportx_app.
IGNORED_TABLES: dict[str, str] = {
    "alembic_version": "Alembic's migration bookkeeping; owned by the migrator, no app grants.",
}
# (table, policy) -> (the only role it may apply to, why it may see every tenant).
CROSS_TENANT_POLICIES: dict[tuple[str, str], tuple[str, str]] = {
    (
        "outbox_events",
        f"outbox_events_relay_{command}",
    ): (RELAY_ROLE, "The outbox relay publishes every tenant's events (WP-007, events.md).")
    for command in ("select", "update", "delete")
} | {
    (table, f"{table}_relay_{command}"): (
        RELAY_ROLE,
        "Housekeeping by the relay (WP-012, migration 0010): only rows past their retention.",
    )
    for table in ("idempotency_keys", "processed_events")
    for command in ("select", "delete")
}
CROSS_TENANT_POLICIES |= {
    (table, f"{table}_maintenance_select"): (
        MIGRATOR_ROLE,
        (
            "Audit retention (WP-018, migration 0014, ADR-027): the migrator-owned clean-up must "
            "see every tenant's rows to know a monthly partition has fully expired; read-only."
        ),
    )
    for table in ("audit_entries", "audit_cutoffs", "audit_archives")
}
CROSS_TENANT_POLICIES[("tenant_domains", "tenant_domains_resolve")] = (
    MIGRATOR_ROLE,
    (
        "Tenant from the address before sign-in (WP-017, migration 0022, REQ-SEC-004): the "
        "migrator-owned SECURITY DEFINER sx_tenant_for_host() reads verified domains of every "
        "tenant and returns one exact match; read-only, verified rows only."
    ),
)
# Everything supportx_relay may do, per table: (table privileges, columns it may UPDATE).
RELAY_PRIVILEGES: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "outbox_events": (
        frozenset({"SELECT", "DELETE"}),
        frozenset({"published_at", "publish_attempts", "last_error", "updated_at"}),
    ),
    "idempotency_keys": (frozenset({"SELECT", "DELETE"}), frozenset()),
    "processed_events": (frozenset({"SELECT", "DELETE"}), frozenset()),
}
REQUIRED_COMMANDS = frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"})
FORBIDDEN_APP_PRIVILEGES = frozenset({"TRUNCATE", "REFERENCES", "TRIGGER"})


@dataclass
class TableReport:
    """Isolation status of one table."""

    name: str
    kind: str
    has_tenant_id: bool = False
    rls_enabled: bool = False
    rls_forced: bool = False
    policies: list[str] = field(default_factory=list)
    app_privileges: set[str] = field(default_factory=set)
    problems: list[str] = field(default_factory=list)


async def _tables(conn: asyncpg.Connection) -> list[asyncpg.Record]:
    return await conn.fetch(
        """
        SELECT c.oid, c.relname, c.relrowsecurity, c.relforcerowsecurity,
               pg_get_userbyid(c.relowner) AS owner
        FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = $1 AND c.relkind IN ('r', 'p')
        ORDER BY c.relname
        """,
        SCHEMA,
    )


async def inspect(conn: asyncpg.Connection) -> list[TableReport]:
    """Report for every table in the schema, with problems filled in."""
    reports: list[TableReport] = []
    for table in await _tables(conn):
        name = table["relname"]
        if name in IGNORED_TABLES:
            continue
        if name in DEFINER_ONLY_TABLES or name in ROLE_TABLES:
            reports.append(await _check_restricted(conn, table))
            continue
        kind = "platform" if name in PLATFORM_TABLES else "tenant"
        report = TableReport(
            name=name,
            kind=kind,
            rls_enabled=table["relrowsecurity"],
            rls_forced=table["relforcerowsecurity"],
        )
        await _check_common(conn, table, report)
        if kind == "tenant":
            await _check_tenant_table(conn, table["oid"], report)
        else:
            allowed, _reason = PLATFORM_TABLES[name]
            if report.app_privileges - allowed:
                report.problems.append(
                    f"{APP_ROLE} has {sorted(report.app_privileges - allowed)} beyond the allowlist"
                )
        reports.append(report)
    return reports


async def _check_restricted(conn: asyncpg.Connection, table: asyncpg.Record) -> TableReport:
    """A definer-only or role-only table: no runtime role beyond its own (ADR-054, D-190)."""
    name = table["relname"]
    report = TableReport(
        name=name,
        kind="restricted",
        rls_enabled=table["relrowsecurity"],
        rls_forced=table["relforcerowsecurity"],
    )
    if not report.rls_enabled:
        report.problems.append("RLS not enabled")
    policies = await conn.fetch(
        "SELECT polname, polroles::regrole[]::text[] AS roles FROM pg_policy WHERE polrelid = $1",
        table["oid"],
    )
    report.policies = [p["polname"] for p in policies]
    owner_role, allowed = (
        (ROLE_TABLES[name][0], ROLE_TABLES[name][1])
        if name in ROLE_TABLES
        else (
            None,
            frozenset(),
        )
    )
    # Straight from the catalogue (lane C, #655): every grantee, PUBLIC included, and column-level
    # grants too, which information_schema.role_table_grants doesn't show.
    for grant in await conn.fetch(
        """
        SELECT CASE WHEN acl.grantee = 0 THEN 'PUBLIC' ELSE acl.grantee::regrole::text END
                 AS grantee, acl.privilege_type
        FROM pg_class c, aclexplode(c.relacl) acl
        WHERE c.oid = $1 AND acl.grantee <> c.relowner
        """,
        table["oid"],
    ):
        if grant["grantee"] != owner_role or grant["privilege_type"] not in allowed:
            report.problems.append(f"{grant['grantee']} has {grant['privilege_type']}")
    for grant in await conn.fetch(
        """
        SELECT a.attname,
               CASE WHEN acl.grantee = 0 THEN 'PUBLIC' ELSE acl.grantee::regrole::text END
                 AS grantee, acl.privilege_type
        FROM pg_attribute a, aclexplode(a.attacl) acl
        WHERE a.attrelid = $1
        """,
        table["oid"],
    ):
        report.problems.append(
            f"{grant['grantee']} has column {grant['privilege_type']} on {grant['attname']}"
        )
    if owner_role is None and policies:
        report.problems.append("a definer-only table has a policy")
    if owner_role is not None:
        if not report.rls_forced:
            report.problems.append("RLS not forced (the owner would bypass it)")
        for policy in policies:
            if list(policy["roles"]) != [owner_role]:
                report.problems.append(
                    f"policy {policy['polname']} must apply only TO {owner_role}"
                )
    return report


async def _check_common(
    conn: asyncpg.Connection, table: asyncpg.Record, report: TableReport
) -> None:
    if not report.rls_enabled:
        report.problems.append("RLS not enabled")
    if not report.rls_forced:
        report.problems.append("RLS not forced (the owner would bypass it)")
    if table["owner"] == APP_ROLE:
        report.problems.append(f"owned by {APP_ROLE}")
    privileges = await conn.fetch(
        """
        SELECT privilege_type FROM information_schema.role_table_grants
        WHERE grantee = $1 AND table_schema = $2 AND table_name = $3
        """,
        APP_ROLE,
        SCHEMA,
        report.name,
    )
    report.app_privileges = {row["privilege_type"] for row in privileges}
    forbidden = report.app_privileges & FORBIDDEN_APP_PRIVILEGES
    if forbidden:
        report.problems.append(f"{APP_ROLE} has forbidden privileges {sorted(forbidden)}")
    policies = await conn.fetch(
        "SELECT polname FROM pg_policy WHERE polrelid = $1 ORDER BY polname", table["oid"]
    )
    report.policies = [row["polname"] for row in policies]
    await _check_relay(conn, table["oid"], report)
    await _check_report(conn, report)


async def _check_report(conn: asyncpg.Connection, report: TableReport) -> None:
    """supportx_report: SELECT only, and only on tenant-scoped tables (RLS filters it)."""
    granted = {
        row["privilege_type"]
        for row in await conn.fetch(
            """
            SELECT privilege_type FROM information_schema.role_table_grants
            WHERE grantee = $1 AND table_schema = $2 AND table_name = $3
            """,
            REPORT_ROLE,
            SCHEMA,
            report.name,
        )
    }
    if granted - {"SELECT"}:
        report.problems.append(f"{REPORT_ROLE} has {sorted(granted - {'SELECT'})}: read only")
    if granted and report.name in PLATFORM_TABLES:
        report.problems.append(f"{REPORT_ROLE} may not read a platform table")


async def _check_relay(conn: asyncpg.Connection, oid: int, report: TableReport) -> None:
    """supportx_relay: exactly RELAY_PRIVILEGES on its tables, nothing anywhere else."""
    allowed_table, allowed_columns = RELAY_PRIVILEGES.get(report.name, (frozenset(), frozenset()))
    table_privileges = {
        row["privilege_type"]
        for row in await conn.fetch(
            """
            SELECT privilege_type FROM information_schema.role_table_grants
            WHERE grantee = $1 AND table_schema = $2 AND table_name = $3
            """,
            RELAY_ROLE,
            SCHEMA,
            report.name,
        )
    }
    if table_privileges - allowed_table:
        report.problems.append(
            f"{RELAY_ROLE} has {sorted(table_privileges - allowed_table)} beyond RELAY_PRIVILEGES"
        )
    # Column-level grants live in pg_attribute.attacl (explicit grants only).
    column_grants = await conn.fetch(
        """
        SELECT a.attname, acl.privilege_type
        FROM pg_attribute a, aclexplode(a.attacl) acl
        WHERE a.attrelid = $1 AND acl.grantee = (SELECT oid FROM pg_roles WHERE rolname = $2)
        """,
        oid,
        RELAY_ROLE,
    )
    for grant in column_grants:
        if grant["privilege_type"] != "UPDATE" or grant["attname"] not in allowed_columns:
            report.problems.append(
                f"{RELAY_ROLE} has column {grant['privilege_type']} on {grant['attname']}"
            )


async def _check_tenant_table(conn: asyncpg.Connection, oid: int, report: TableReport) -> None:
    column = await conn.fetchrow(
        """
        SELECT format_type(a.atttypid, a.atttypmod) AS type, a.attnotnull
        FROM pg_attribute a WHERE a.attrelid = $1 AND a.attname = 'tenant_id' AND NOT a.attisdropped
        """,
        oid,
    )
    report.has_tenant_id = column is not None
    if column is None:
        report.problems.append("no tenant_id column (add it, or allowlist as a platform table)")
    elif column["type"] != "uuid" or not column["attnotnull"]:
        report.problems.append("tenant_id must be uuid NOT NULL")
    await _check_tenant_policies(conn, oid, report)
    await _check_indexes(conn, oid, report)


async def _check_tenant_policies(conn: asyncpg.Connection, oid: int, report: TableReport) -> None:
    policies = await conn.fetch(
        """
        SELECT polname, polcmd::text AS polcmd,
               pg_get_expr(polqual, polrelid) AS using_expr,
               pg_get_expr(polwithcheck, polrelid) AS check_expr,
               0 = ANY(polroles) AS for_public,
               ARRAY(SELECT rolname FROM pg_roles WHERE oid = ANY(polroles)) AS roles
        FROM pg_policy WHERE polrelid = $1
        """,
        oid,
    )
    covered: set[str] = set()
    commands = {
        "r": {"SELECT"},
        "a": {"INSERT"},
        "w": {"UPDATE"},
        "d": {"DELETE"},
        "*": REQUIRED_COMMANDS,
    }
    for policy in policies:
        cross_tenant = CROSS_TENANT_POLICIES.get((report.name, policy["polname"]))
        if cross_tenant is not None:
            if policy["for_public"] or list(policy["roles"]) != [cross_tenant[0]]:
                report.problems.append(
                    f"policy {policy['polname']} must apply only TO {cross_tenant[0]}"
                )
            continue  # allowlisted; does not count towards the tenant policies below
        expressions = [e for e in (policy["using_expr"], policy["check_expr"]) if e]
        if not expressions or any(e.strip().lower() == "true" for e in expressions):
            report.problems.append(f"policy {policy['polname']} is not tenant-restricted")
            continue
        if not all(
            "app.tenant_id" in e and "tenant_id" in e.replace("app.tenant_id", "")
            for e in expressions
        ):
            report.problems.append(
                f"policy {policy['polname']} does not compare tenant_id with app.tenant_id"
            )
            continue
        covered |= commands[policy["polcmd"]]
    missing = REQUIRED_COMMANDS - covered
    if missing:
        report.problems.append(f"no tenant policy for {sorted(missing)}")


async def _check_indexes(conn: asyncpg.Connection, oid: int, report: TableReport) -> None:
    indexes = await conn.fetch(
        """
        SELECT ic.relname AS index_name,
               (SELECT a.attname FROM pg_attribute a
                 WHERE a.attrelid = i.indrelid AND a.attnum = i.indkey[0]) AS first_column,
               i.indnatts AS columns
        FROM pg_index i JOIN pg_class ic ON ic.oid = i.indexrelid
        WHERE i.indrelid = $1
        """,
        oid,
    )
    for index in indexes:
        if index["columns"] > 1 and index["first_column"] != "tenant_id":
            report.problems.append(f"index {index['index_name']} does not start with tenant_id")


async def role_problems(conn: asyncpg.Connection) -> list[str]:
    """Problems with the runtime roles themselves (application, relay and reporting)."""
    problems = []
    for name in (APP_ROLE, RELAY_ROLE, REPORT_ROLE, ADDRESSES_ROLE, PLATFORM_AUDIT_WRITER_ROLE):
        role = await conn.fetchrow(
            "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = $1", name
        )
        if role is None:
            problems.append(f"role {name} does not exist")
            continue
        if role["rolsuper"]:
            problems.append(f"{name} is a superuser")
        if role["rolbypassrls"]:
            problems.append(f"{name} has BYPASSRLS")
    return problems


def render(reports: list[TableReport], extra: list[str]) -> str:
    """Plain-text table for humans and CI logs."""
    lines = [f"{'table':28} {'kind':9} {'tenant_id':9} {'RLS':4} {'forced':6} policies"]
    lines.extend(
        f"{r.name:28} {r.kind:9} {'yes' if r.has_tenant_id else '-':9} "
        f"{'yes' if r.rls_enabled else 'NO':4} {'yes' if r.rls_forced else 'NO':6} "
        f"{', '.join(r.policies) or '-'}"
        for r in reports
    )
    problems = extra + [f"{r.name}: {p}" for r in reports for p in r.problems]
    lines.append("")
    lines.extend(f"FAIL {p}" for p in problems)
    lines.append("RLS guard: FAIL" if problems else "RLS guard: PASS")
    return "\n".join(lines) + "\n"


async def run(url: str) -> tuple[list[TableReport], list[str]]:
    """Inspect the database at `url` (any role that can read the catalogs)."""
    conn = await asyncpg.connect(url)
    try:
        return await inspect(conn), await role_problems(conn)
    finally:
        await conn.close()


def main() -> int:  # pragma: no cover - thin CLI over tested functions
    """`make db-guard`: check the dev database (SUPPORTX_MIGRATION_DATABASE_URL)."""
    url = Settings().migration_database_url
    if url is None:
        sys.stderr.write("SUPPORTX_MIGRATION_DATABASE_URL is not set (make backend-env)\n")
        return 2
    reports, extra = asyncio.run(run(url.get_secret_value()))
    sys.stdout.write(render(reports, extra))
    return 1 if extra or any(r.problems for r in reports) else 0


if __name__ == "__main__":  # pragma: no cover - CLI entry point
    sys.exit(main())
