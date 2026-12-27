"""Migration 0289: the report page's footer line as a tenant setting (VMQA-55 PR B), expand only.

The upgrade adds a nullable footer of at most 200 characters (varchar); the downgrade refuses
(rule 5h) while any tenant has written one, as dropping the column would lose it, and with none
it drops the column cleanly.
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0289-1"  # 0289's down revision, whichever head it is re-pointed onto


async def _footer(admin_url: str, *, clear: bool = False) -> None:
    conn = await asyncpg.connect(admin_url)
    try:
        if clear:
            await conn.execute("UPDATE report_settings SET footer_text = NULL")
            return
        tenant = uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Footers', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        await conn.execute(
            "INSERT INTO report_settings (tenant_id, footer_text) VALUES ($1, $2)",
            tenant,
            "Internal use only, Finance",
        )
        with pytest.raises(asyncpg.StringDataRightTruncationError):
            await conn.execute(
                "UPDATE report_settings SET footer_text = $2 WHERE tenant_id = $1",
                tenant,
                "x" * 201,
            )
    finally:
        await conn.close()


async def _gone(admin_url: str) -> bool:
    conn = await asyncpg.connect(admin_url)
    try:
        found = await conn.fetchval(
            "SELECT count(*) FROM information_schema.columns"
            " WHERE table_name = 'report_settings' AND column_name = 'footer_text'"
        )
        return int(found) == 0
    finally:
        await conn.close()


def test_a_footer_is_kept_and_the_downgrade_refuses_while_a_tenant_has_one(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to="0289")
    try:
        asyncio.run(_footer(database.admin_url))
        with pytest.raises(Exception, match="its own report footer"):
            db_testing.downgrade(database.migrator_url, BEFORE)
        asyncio.run(_footer(database.admin_url, clear=True))
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_gone(database.admin_url))
    finally:
        db_testing.destroy(db_config, database)
