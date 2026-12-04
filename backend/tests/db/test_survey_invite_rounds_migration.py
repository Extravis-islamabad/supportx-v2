"""Migration 0216 (survey invite rounds and settings) never loses data (rule 5h).

Up, down and up again while no tenant has survey settings or a later-round or typed invite;
refused once a tenant has a settings row. The settings table forces RLS from the start. The
behaviour: tests/db/test_survey_sending.py and test_survey_settings_api.py.
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

REVISION = "0216"
BEFORE = "0220"  # its down revision


async def _state(url: str) -> tuple[bool, bool]:
    """Whether the settings table exists, and whether it forces RLS."""
    conn = await asyncpg.connect(url)
    try:
        row = await conn.fetchrow(
            "SELECT relrowsecurity AND relforcerowsecurity AS forced FROM pg_class"
            " WHERE oid = to_regclass('work_item_survey_settings')"
        )
        return row is not None, bool(row and row["forced"])
    finally:
        await conn.close()


async def _with_settings(url: str) -> None:
    conn = await asyncpg.connect(url)
    try:
        tenant = uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Surveys', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            await conn.execute(
                "INSERT INTO work_item_survey_settings (tenant_id, anonymous_min_group)"
                " VALUES ($1, 7)",
                tenant,
            )
    finally:
        await conn.close()


def test_0216_upgrades_downgrades_and_refuses_while_settings_exist(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        assert asyncio.run(_state(database.admin_url)) == (False, False)
        db_testing.migrate(database.migrator_url, REVISION)
        assert asyncio.run(_state(database.admin_url)) == (True, True)
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_state(database.admin_url)) == (False, False)
        db_testing.migrate(database.migrator_url, REVISION)
        asyncio.run(_with_settings(database.admin_url))
        with pytest.raises(Exception, match="downgrade refused"):
            db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_state(database.admin_url)) == (True, True)
    finally:
        db_testing.destroy(db_config, database)
