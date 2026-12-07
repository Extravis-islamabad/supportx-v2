"""Migration 0235: reports' week may start on Saturday (REQ-RPT-028 AC2), expand only.

The upgrade lets a tenant store 'saturday'; the downgrade refuses (rule 5h) while one does, as
the old check would refuse that row, and with none it goes back cleanly to Monday or Sunday.
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0235-1"  # 0235's down revision, whichever head it is re-pointed onto


async def _saturday_refused(admin_url: str) -> None:
    """After the downgrade the old check is back: no row may say Saturday (lane B, #797)."""
    conn = await asyncpg.connect(admin_url)
    try:
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute("UPDATE report_settings SET week_start = 'saturday'")
    finally:
        await conn.close()


async def _saturday(admin_url: str, *, back_to_monday: bool = False) -> None:
    conn = await asyncpg.connect(admin_url)
    try:
        if back_to_monday:
            await conn.execute("UPDATE report_settings SET week_start = 'monday'")
            return
        tenant = uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Weeks', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        await conn.execute(
            "INSERT INTO report_settings (tenant_id, week_start) VALUES ($1, 'saturday')", tenant
        )
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "UPDATE report_settings SET week_start = 'friday' WHERE tenant_id = $1", tenant
            )
    finally:
        await conn.close()


def test_saturday_is_allowed_and_the_downgrade_refuses_while_a_tenant_uses_it(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to="0235")
    try:
        asyncio.run(_saturday(database.admin_url))
        with pytest.raises(Exception, match="Saturday"):
            db_testing.downgrade(database.migrator_url, BEFORE)
        asyncio.run(_saturday(database.admin_url, back_to_monday=True))
        db_testing.downgrade(database.migrator_url, BEFORE)
        asyncio.run(_saturday_refused(database.admin_url))
    finally:
        db_testing.destroy(db_config, database)
