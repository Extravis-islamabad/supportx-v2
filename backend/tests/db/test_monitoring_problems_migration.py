"""Migration 0208 (MonetX problems and policies) never loses data.

Up, down and up again while no tenant has a policy, a problem or a webhook secret; refused once
one does (rule 5h). The webhook's tenant lookup is a definer only the app role may run. The
behaviour: tests/db/test_monitoring_problems.py.
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0207"  # 0208's down revision
TABLES = ("monitoring_policies", "monitoring_problems")


async def _exist(url: str) -> set[bool]:
    conn = await asyncpg.connect(url)
    try:
        return {
            bool(await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", table))
            for table in TABLES
        }
    finally:
        await conn.close()


async def _lookup_rights(url: str) -> tuple[bool, bool]:
    """Whether the app role, and PUBLIC, may run the webhook's tenant lookup."""
    conn = await asyncpg.connect(url)
    try:
        app = await conn.fetchval(
            "SELECT has_function_privilege('supportx_app', 'monitoring_webhook_tenant(uuid)',"
            " 'EXECUTE')"
        )
        public = await conn.fetchval(
            "SELECT bool_or(a.grantee = 0) FROM pg_proc p, aclexplode(p.proacl) a"
            " WHERE p.proname = 'monitoring_webhook_tenant'"
        )
        return bool(app), bool(public)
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
        assert asyncio.run(_lookup_rights(database.admin_url)) == (True, False)
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_exist(database.admin_url)) == {False}
        db_testing.migrate(database.migrator_url, "0208")
        asyncio.run(_with_a_policy(database.admin_url))
        with pytest.raises(Exception, match="downgrade refused"):
            db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_exist(database.admin_url)) == {True}
    finally:
        db_testing.destroy(db_config, database)
