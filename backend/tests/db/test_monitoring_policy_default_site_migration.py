"""Migration 0227: a MonetX policy's default site (REQ-INT-045 AC3(b)), expand only.

Up, down and up again while no policy has a default site; the downgrade refuses (rule 5h) once
one does, and goes back cleanly after it is cleared. The behaviour:
tests/db/test_monitoring_site_scope.py.
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0225"  # 0227's down revision
AFTER = "0227"


async def _has_column(url: str) -> bool:
    conn = await asyncpg.connect(url)
    try:
        return bool(
            await conn.fetchval(
                "SELECT count(*) FROM information_schema.columns"
                " WHERE table_name = 'monitoring_policies' AND column_name = 'default_site_id'"
            )
        )
    finally:
        await conn.close()


async def _with_a_default_site(url: str, *, clear: bool = False) -> None:
    conn = await asyncpg.connect(url)
    try:
        if clear:
            await conn.execute("UPDATE monitoring_policies SET default_site_id = NULL")
            return
        tenant, connection = uuid.uuid4(), uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'MonetX sites', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            await conn.execute(
                "INSERT INTO monitoring_connections (id, tenant_id, name, base_url)"
                " VALUES ($1, $2, 'MonetX', 'https://m.example.com')",
                connection,
                tenant,
            )
            await conn.execute(
                "INSERT INTO monitoring_policies (id, tenant_id, connection_id, name,"
                " default_site_id) VALUES ($1, $2, $3, 'P', $4)",
                uuid.uuid4(),
                tenant,
                connection,
                uuid.uuid4(),
            )
    finally:
        await conn.close()


def test_0227_round_trips_and_refuses_while_a_policy_has_a_default_site(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        assert not asyncio.run(_has_column(database.admin_url))
        db_testing.migrate(database.migrator_url, AFTER)
        assert asyncio.run(_has_column(database.admin_url))
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert not asyncio.run(_has_column(database.admin_url))
        db_testing.migrate(database.migrator_url, AFTER)
        asyncio.run(_with_a_default_site(database.admin_url))
        with pytest.raises(Exception, match="downgrade refused"):
            db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_has_column(database.admin_url))
        asyncio.run(_with_a_default_site(database.admin_url, clear=True))
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert not asyncio.run(_has_column(database.admin_url))
    finally:
        db_testing.destroy(db_config, database)
