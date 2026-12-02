"""0218: the reporting role reads survey results, never who answered (survey report sources).

Column-level grants only: the person, the record, the mail token, the actor columns and the free
text are never readable by supportx_report, on any survey table (Haider, 2026-11-30; lane A's
note on created_by / updated_by). Nothing is writable, and RLS still applies (no BYPASSRLS).
"""

import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any

import asyncpg


def _migration() -> ModuleType:
    """0218 itself, so the test checks the very column lists the migration grants."""
    path = Path(__file__).parents[2] / "migrations" / "versions" / "0218_survey_report_grants.py"
    spec = importlib.util.spec_from_file_location("migration_0218", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


grants = _migration()

SURVEY_TABLES = (
    "survey_definitions",
    "survey_versions",
    "survey_counters",
    "survey_invites",
    "survey_responses",
    "survey_answers",
    "survey_free_text",
)
# Never readable by reports, wherever the column exists.
PERSONAL = ("requester_id", "token_hash", "work_item_id", "created_by", "updated_by", "body")


async def _privileges(conn: asyncpg.Connection, table: str) -> dict[str, bool]:
    rows = await conn.fetch(
        "SELECT column_name, has_column_privilege('supportx_report', $1, column_name, 'SELECT')"
        " AS readable FROM information_schema.columns WHERE table_name = $1",
        table,
    )
    return {r["column_name"]: r["readable"] for r in rows}


async def test_0218_reports_read_exactly_the_granted_survey_columns(
    migrated_db: Any,  # noqa: ANN401 - the throwaway database fixture
) -> None:
    conn = await asyncpg.connect(migrated_db.migrator_url)
    try:
        for table in SURVEY_TABLES:
            readable = await _privileges(conn, table)
            assert readable, table  # the table exists
            granted = set(grants.GRANTS.get(table, ()))
            assert {c for c, ok in readable.items() if ok} == granted, table
            for column in PERSONAL:
                assert not readable.get(column, False), (table, column)
            writes = await conn.fetchval(
                "SELECT has_table_privilege('supportx_report', $1, 'INSERT')"
                " OR has_table_privilege('supportx_report', $1, 'UPDATE')"
                " OR has_table_privilege('supportx_report', $1, 'DELETE')",
                table,
            )
            assert writes is False, table
        bypass = await conn.fetchval(
            "SELECT rolbypassrls FROM pg_roles WHERE rolname = 'supportx_report'"
        )
        assert bypass is False
    finally:
        await conn.close()
