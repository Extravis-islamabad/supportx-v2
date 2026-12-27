"""Migration 0299 (WP-065 B9; D-232): disposal approval never loses an admin's choice or a request.

Up, down and up again while unused; once a tenant turns the setting on (or has a request) the
downgrade is refused and everything stays (rule 5h).
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

REVISION = "0299"
BEFORE = "0295"  # 0299's down revision (re-pointed with it at its queue turn)


async def _tables(url: str) -> int:
    conn = await asyncpg.connect(url)
    try:
        found = await conn.fetchval(
            "SELECT count(*) FROM information_schema.tables WHERE table_name IN"
            " ('asset_disposal_requests', 'asset_disposal_approval_types')"
        )
        return int(found)
    finally:
        await conn.close()


async def _mode_column(url: str) -> int:
    conn = await asyncpg.connect(url)
    try:
        found = await conn.fetchval(
            "SELECT count(*) FROM information_schema.columns"
            " WHERE table_name = 'asset_settings' AND column_name = 'disposal_approval_mode'"
        )
        return int(found)
    finally:
        await conn.close()


async def _tenant_with_approval_on(url: str) -> None:
    conn = await asyncpg.connect(url)
    try:
        tenant = uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Disposals', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        await conn.execute(
            "INSERT INTO asset_settings (tenant_id, disposal_approval_mode) VALUES ($1, 'all')",
            tenant,
        )
    finally:
        await conn.close()


async def _bad_mode_refused(url: str) -> bool:
    conn = await asyncpg.connect(url)
    try:
        tenant = uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Bad', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        try:
            await conn.execute(
                "INSERT INTO asset_settings (tenant_id, disposal_approval_mode)"
                " VALUES ($1, 'sometimes')",
                tenant,
            )
        except asyncpg.CheckViolationError:
            return True
        return False
    finally:
        await conn.close()


def test_0299_upgrades_downgrades_and_refuses_once_approval_is_on(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        assert asyncio.run(_tables(database.admin_url)) == 0
        db_testing.migrate(database.migrator_url, REVISION)
        assert asyncio.run(_tables(database.admin_url)) == 2
        assert asyncio.run(_mode_column(database.admin_url)) == 1
        assert asyncio.run(_bad_mode_refused(database.admin_url)) is True
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_tables(database.admin_url)) == 0
        assert asyncio.run(_mode_column(database.admin_url)) == 0
        db_testing.migrate(database.migrator_url, REVISION)
        asyncio.run(_tenant_with_approval_on(database.admin_url))
        with pytest.raises(Exception, match="downgrade refused"):
            db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_tables(database.admin_url)) == 2
    finally:
        db_testing.destroy(db_config, database)
