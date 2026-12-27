"""Migration 0245 (D-224): an SLA update target may take its resolution target's calendar.

Up, down and up again; existing rows keep their source (no data step); once a tenant's update
row follows resolution (NULL source), the downgrade is refused and the schema stays; once that
row has a calendar of its own again, the downgrade goes through (lane B's #958 review).
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0243"  # 0245's down revision


async def _nullable(url: str) -> bool:
    conn = await asyncpg.connect(url)
    try:
        found = await conn.fetchval(
            "SELECT is_nullable FROM information_schema.columns"
            " WHERE table_name = 'sla_policy_targets' AND column_name = 'source'"
        )
        return bool(found == "YES")
    finally:
        await conn.close()


async def _give_every_row_its_own_calendar(url: str) -> None:
    """What an admin does before a downgrade: every "Same as resolution" row gets a source.

    The admin URL is the superuser (RLS does not apply), so one statement covers every tenant.
    """
    conn = await asyncpg.connect(url)
    try:
        await conn.execute(
            "UPDATE sla_policy_targets SET source = 'site' WHERE source IS NULL AND kind = 'update'"
        )
    finally:
        await conn.close()


async def _tenant_follows_resolution(url: str) -> None:
    conn = await asyncpg.connect(url)
    try:
        tenant, policy = uuid.uuid4(), uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Cadence', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            await conn.execute(
                "INSERT INTO sla_policies (id, tenant_id, name, record_type, position)"
                " VALUES ($1, $2, 'P', 'incident', 1)",
                policy,
                tenant,
            )
            await conn.execute(
                "INSERT INTO sla_policy_targets (id, tenant_id, policy_id, kind, priority, amount,"
                " unit, source) VALUES ($1, $2, $3, 'update', 'p1', 2, 'hours', NULL)",
                uuid.uuid4(),
                tenant,
                policy,
            )
    finally:
        await conn.close()


def test_0245_up_down_up_and_refused_while_an_update_row_follows_resolution(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        db_testing.migrate(database.migrator_url, "0245")
        assert asyncio.run(_nullable(database.admin_url))
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert not asyncio.run(_nullable(database.admin_url))
        db_testing.migrate(database.migrator_url, "0245")
        asyncio.run(_tenant_follows_resolution(database.admin_url))
        with pytest.raises(Exception, match="downgrade refused"):
            db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_nullable(database.admin_url))
        asyncio.run(_give_every_row_its_own_calendar(database.admin_url))
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert not asyncio.run(_nullable(database.admin_url))
    finally:
        db_testing.destroy(db_config, database)
