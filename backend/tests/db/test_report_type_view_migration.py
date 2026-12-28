"""Migration 9054 (a placeholder number): the type tree view gains the category and kind (BID-054).

Up: the view has both, and the reporting role still reads it (its grants stay). Down: 0234's
view again, granted again (columns can't be dropped in place, so it is made anew).
"""

import asyncio

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

REVISION = "9054"
BEFORE = "9054-1"  # its down revision, whichever head it is re-pointed onto
VIEW = "rpt_assets_product_type_tree"


async def _columns_and_grant(admin_url: str) -> tuple[list[str], bool]:
    conn = await asyncpg.connect(admin_url)
    try:
        rows = await conn.fetch(
            "SELECT column_name FROM information_schema.columns WHERE table_name = $1"
            " ORDER BY ordinal_position",
            VIEW,
        )
        granted = await conn.fetchval(
            "SELECT has_table_privilege('supportx_report', $1, 'SELECT')", VIEW
        )
        return [r["column_name"] for r in rows], bool(granted)
    finally:
        await conn.close()


def test_9054_adds_category_and_kind_and_keeps_the_report_grant(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=REVISION)
    try:
        after, granted = asyncio.run(_columns_and_grant(database.admin_url))
        assert after == ["tenant_id", "id", "parent_id", "category", "kind"]
        assert granted
        db_testing.downgrade(database.migrator_url, BEFORE)
        before, granted = asyncio.run(_columns_and_grant(database.admin_url))
        assert before == ["tenant_id", "id", "parent_id"]
        assert granted
    finally:
        db_testing.destroy(db_config, database)
