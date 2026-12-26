"""Migration 0294: an asset held by a location (WP-065, BID-011), expand only.

The upgrade adds `assets.held_at_site_id` and lets a holding be of kind location; the downgrade
refuses (rule 5h) while any asset is held by a location, and with none it goes back cleanly.
"""

import asyncio
import uuid

import asyncpg
import pytest

from tests.db.test_asset_building_migration import _asset_with_a_room
from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0294-1"  # 0294's down revision, whichever head it is re-pointed onto


async def _held(url: str, tenant: uuid.UUID, *, clear: bool = False) -> None:
    conn = await asyncpg.connect(url)
    try:
        site = None if clear else uuid.uuid4()
        await conn.execute(
            "UPDATE assets SET held_at_site_id = $1 WHERE tenant_id = $2", site, tenant
        )
        await conn.execute("UPDATE assets SET room = NULL WHERE tenant_id = $1", tenant)
    finally:
        await conn.close()


async def _kinds(url: str) -> str:
    conn = await asyncpg.connect(url)
    try:
        found: str = await conn.fetchval(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
            " WHERE conname = 'ck_asset_assignments_holder_kind'"
        )
        return found
    finally:
        await conn.close()


def test_a_location_holder_is_kept_and_the_downgrade_refuses_while_one_exists(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to="0294")
    try:
        assert "'location'" in asyncio.run(_kinds(database.admin_url))
        tenant = asyncio.run(_asset_with_a_room(database.admin_url))
        asyncio.run(_held(database.admin_url, tenant))
        with pytest.raises(Exception, match="held by a location"):
            db_testing.downgrade(database.migrator_url, BEFORE)
        asyncio.run(_held(database.admin_url, tenant, clear=True))
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert "'location'" not in asyncio.run(_kinds(database.admin_url))
    finally:
        db_testing.destroy(db_config, database)
