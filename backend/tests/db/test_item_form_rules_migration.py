"""Migration 0215 (item form sections and rules; WP-047b S2a).

Expand only: two JSONB arrays on catalog_items with their size check. Up, down and up again;
the downgrade drops only what 0215 added (rule 5h).
"""

import asyncio

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0207"  # 0215's down revision (re-pointed with it at its queue turn)
COLUMNS = {"form_sections", "form_rules"}


async def _columns(url: str) -> set[str]:
    conn = await asyncpg.connect(url)
    try:
        rows = await conn.fetch(
            "SELECT column_name FROM information_schema.columns"
            " WHERE table_name = 'catalog_items' AND column_name = ANY($1::text[])",
            sorted(COLUMNS),
        )
        return {r["column_name"] for r in rows}
    finally:
        await conn.close()


def test_0215_adds_the_form_arrays_and_its_downgrade_drops_only_them(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        assert asyncio.run(_columns(database.admin_url)) == set()
        db_testing.migrate(database.migrator_url, "0215")
        assert asyncio.run(_columns(database.admin_url)) == COLUMNS
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_columns(database.admin_url)) == set()
        db_testing.migrate(database.migrator_url, "0215")
        assert asyncio.run(_columns(database.admin_url)) == COLUMNS
    finally:
        db_testing.destroy(db_config, database)
