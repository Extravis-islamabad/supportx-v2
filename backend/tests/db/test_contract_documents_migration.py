"""Migration 0284 (WP-065 item 44): file_links may name a contract as its owner.

Up, down and up again: the owner check admits 'contract' only once upgraded, and keeps every
earlier owner type. (The downgrade's refusal while a contract holds a file needs a stored file
with its data key, so it is covered by review, not by this test, as 0279's.)
"""

import asyncio

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0281"  # 0284's down revision (re-pointed at its queue turn)
EARLIER = ("work_item", "conversation_entry", "draft", "branding", "kb_article", "asset_disposal",
           "asset", "kb_import", "software_licence")  # fmt: skip


async def _check(url: str) -> str:
    conn = await asyncpg.connect(url)
    try:
        return str(
            await conn.fetchval(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
                " WHERE conname = 'ck_file_links_owner_type'"
            )
        )
    finally:
        await conn.close()


def test_0284_admits_a_contract_owner_up_down_up(db_config: db_testing.DbTestConfig) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        assert "'contract'" not in asyncio.run(_check(database.admin_url))
        db_testing.migrate(database.migrator_url, "0284")
        after = asyncio.run(_check(database.admin_url))
        assert "'contract'" in after
        assert all(f"'{kind}'" in after for kind in EARLIER)
        db_testing.downgrade(database.migrator_url, BEFORE)
        down = asyncio.run(_check(database.admin_url))
        assert "'contract'" not in down
        assert all(f"'{kind}'" in down for kind in EARLIER)  # the downgrade keeps them too
        db_testing.migrate(database.migrator_url, "0284")
        again = asyncio.run(_check(database.admin_url))
        assert "'contract'" in again
        assert all(f"'{kind}'" in again for kind in EARLIER)
    finally:
        db_testing.destroy(db_config, database)
