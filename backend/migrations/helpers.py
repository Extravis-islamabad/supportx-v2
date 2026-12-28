"""Helpers for migration scripts (docs/architecture/tenancy.md).

Every tenant-scoped table, right after `op.create_table(...)`:

    enable_tenant_rls("tickets")
    grant_app("tickets")
"""

from collections.abc import Sequence

from alembic import op

from app.shared.db.rls import (
    APP_DML_PRIVILEGES,
    APP_ROLE,
    actor_audit_statements,
    app_grant_statements,
    definer_function_statements,
    definer_only_table_statements,
    drop_definer_function_statements,
    drop_tenant_rls_statements,
    function_grant_statements,
    internal_function_statements,
    platform_downgrade_refusal_statements,
    platform_rls_statements,
    replace_function_body_statements,
    report_column_grant_statements,
    report_grant_statements,
    report_revoke_statements,
    role_table_statements,
    tenant_rls_statements,
)


def enable_tenant_rls(table: str, column: str = "tenant_id") -> None:
    """ENABLE + FORCE RLS and create the SELECT/INSERT/UPDATE/DELETE tenant policies."""
    for statement in tenant_rls_statements(table, column):
        op.execute(statement)


def disable_tenant_rls(table: str) -> None:
    """Reverse of `enable_tenant_rls` (only for downgrades that keep the table)."""
    for statement in drop_tenant_rls_statements(table):
        op.execute(statement)


def enable_actor_audit(table: str) -> None:
    """Fill created_by/updated_by from the transaction's app.user_id (trigger from migration 0002).

    Works for every write path, including raw SQL; created_by can never be changed afterwards.
    """
    for statement in actor_audit_statements(table):
        op.execute(statement)


def grant_app(table: str, privileges: tuple[str, ...] = APP_DML_PRIVILEGES) -> None:
    """Give supportx_app exactly `privileges` on `table` (never TRUNCATE)."""
    for statement in app_grant_statements(table, privileges):
        op.execute(statement)


def grant_report(table: str) -> None:
    """Let supportx_report read `table` (WP-035, ADR-033): tables a reporting source reads."""
    for statement in report_grant_statements(table):
        op.execute(statement)


def grant_report_columns(table: str, columns: Sequence[str]) -> None:
    """Let supportx_report read only `columns` of `table` (a table with free text in it)."""
    for statement in report_column_grant_statements(table, columns):
        op.execute(statement)


def revoke_report(table: str) -> None:
    """Reverse of `grant_report` (downgrades)."""
    for statement in report_revoke_statements(table):
        op.execute(statement)


def create_definer_function(  # noqa: PLR0913 - one function's parts, explicit
    name: str,
    arguments: str,
    returns: str,
    body: str,
    *,
    language: str = "sql",
    volatility: str = "STABLE",
    grantee: str = APP_ROLE,
) -> None:
    """A migrator-owned SECURITY DEFINER function, fixed search_path, EXECUTE for one role.

    The one way a migration makes one (#476, D-168): the body is reviewed with the migration;
    everything that decides who may run it is here. `grantee`: the app unless named (ADR-054).
    The body must name its tenant in every query: a definer runs as the migrator, whose
    maintenance policies are `USING (true)`, so RLS doesn't narrow it.
    """
    for statement in definer_function_statements(
        name, arguments, returns, body, language=language, volatility=volatility, grantee=grantee
    ):
        op.execute(statement)


def grant_function_execute(signature: str, role: str) -> None:
    """EXECUTE on an existing definer for one more runtime role (ADR-054: a second writer)."""
    for statement in function_grant_statements(signature, role):
        op.execute(statement)


def enable_platform_rls(table: str, privileges: tuple[str, ...]) -> None:
    """An installation-wide table (no tenant_id) the app reaches for every tenant (D-250).

    List it in tooling/rls_guard.py PLATFORM_TABLES with the same rights; never DELETE.
    """
    for statement in platform_rls_statements(table, privileges):
        op.execute(statement)


def refuse_platform_downgrade_while(table: str, condition: str, message: str) -> None:
    """Rule 5h for a platform table: refuse its downgrade while rows match `condition` (D-250)."""
    for statement in platform_downgrade_refusal_statements(table, condition, message):
        op.execute(statement)


def restrict_table_to_role(table: str, role: str, privileges: tuple[str, ...]) -> None:
    """A table only one non-app runtime role reaches (D-190: the address job's run records).

    Its policy is `USING (true)`: only for tables with no tenant data. Every other runtime role's
    grants are revoked.
    """
    for statement in role_table_statements(table, role, privileges):
        op.execute(statement)


def make_definer_only(table: str) -> None:
    """A table only its owner's definers reach: RLS on, no policy, every runtime role revoked."""
    for statement in definer_only_table_statements(table):
        op.execute(statement)


def drop_definer_function(signature: str) -> None:
    """Reverse of `create_definer_function` (downgrades), e.g. `audit_erase_access(uuid)`."""
    for statement in drop_definer_function_statements(signature):
        op.execute(statement)


def create_internal_function(  # noqa: PLR0913 - one function's parts, explicit
    name: str,
    arguments: str,
    returns: str,
    body: str,
    *,
    language: str = "plpgsql",
    volatility: str = "VOLATILE",
) -> None:
    """A migrator-owned definer only other definers call: closed to PUBLIC, granted to no one."""
    for statement in internal_function_statements(
        name, arguments, returns, body, language=language, volatility=volatility
    ):
        op.execute(statement)


def replace_function_body(  # noqa: PLR0913 - one function's parts, explicit
    name: str,
    arguments: str,
    returns: str,
    body: str,
    *,
    language: str = "plpgsql",
    volatility: str = "VOLATILE",
) -> None:
    """A new body for an existing definer, same signature: its grants stay exactly as they are."""
    for statement in replace_function_body_statements(
        name, arguments, returns, body, language=language, volatility=volatility
    ):
        op.execute(statement)
