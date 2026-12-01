"""Migration 0208 (MonetX problems and policies) never loses data.

Up, down and up again while no tenant has a policy, a problem or a webhook secret; refused once
one does (rule 5h). No definer: the webhook's URL names its tenant (#660). The behaviour:
tests/db/test_monitoring_problems.py.
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0211"  # 0208's down revision
TABLES = ("monitoring_policies", "monitoring_problems")


async def _exist(url: str) -> set[bool]:
    conn = await asyncpg.connect(url)
    try:
        found = {
            bool(await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", table))
            for table in TABLES
        }
        # D-194: the device's MonetX host group arrives and leaves with the tables.
        found.add(
            bool(
                await conn.fetchval(
                    "SELECT count(*) FROM information_schema.columns"
                    " WHERE table_name = 'monitoring_devices' AND column_name = 'host_group'"
                )
            )
        )
        return found
    finally:
        await conn.close()


async def _with_a_policy(url: str) -> None:
    conn = await asyncpg.connect(url)
    try:
        tenant, connection = uuid.uuid4(), uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'MonetX', $2)",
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
                "INSERT INTO monitoring_policies (id, tenant_id, connection_id, name)"
                " VALUES ($1, $2, $3, 'P')",
                uuid.uuid4(),
                tenant,
                connection,
            )
    finally:
        await conn.close()


def test_0208_upgrades_downgrades_and_refuses_while_a_policy_exists(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        assert asyncio.run(_exist(database.admin_url)) == {False}
        db_testing.migrate(database.migrator_url, "0208")
        assert asyncio.run(_exist(database.admin_url)) == {True}
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_exist(database.admin_url)) == {False}
        db_testing.migrate(database.migrator_url, "0208")
        asyncio.run(_with_a_policy(database.admin_url))
        with pytest.raises(Exception, match="downgrade refused"):
            db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_exist(database.admin_url)) == {True}
    finally:
        db_testing.destroy(db_config, database)
