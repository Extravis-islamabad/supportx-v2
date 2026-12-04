"""0218 and 0222: reports read survey results, never who answered (survey report sources).

Column-level grants only: the person, the record, the mail token, the actor columns and the free
text are never readable by supportx_report, on any survey table (Haider, 2026-11-30; lane A's
note on created_by / updated_by). Nothing is writable, and RLS still applies (no BYPASSRLS).
"""

import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any

import asyncpg


def _migration(name: str) -> ModuleType:
    """The migration itself, so the test checks the very column lists it grants."""
    path = Path(__file__).parents[2] / "migrations" / "versions" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"migration_{name}", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# 0222 replaces survey_invites' column list (0218's plus the record type, D-199 follow-up).
GRANTED: dict[str, tuple[str, ...]] = {
    **_migration("0218_survey_report_grants").GRANTS,
    **_migration("0222_survey_report_record_type").GRANTS,
}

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


async def test_reports_read_exactly_the_granted_survey_columns(
    migrated_db: Any,  # noqa: ANN401 - the throwaway database fixture
) -> None:
    conn = await asyncpg.connect(migrated_db.migrator_url)
    try:
        for table in SURVEY_TABLES:
            readable = await _privileges(conn, table)
            assert readable, table  # the table exists
            granted = set(GRANTED.get(table, ()))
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


def test_0222_adds_only_the_record_type_to_0218s_invite_columns() -> None:
    before = _migration("0218_survey_report_grants").GRANTS["survey_invites"]
    after = _migration("0222_survey_report_record_type")
    assert before == after.BEFORE  # its downgrade restores exactly 0218's list
    assert set(after.GRANTS["survey_invites"]) - set(before) == {"record_type"}
