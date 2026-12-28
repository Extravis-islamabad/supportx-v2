"""Migration 9035 (a placeholder number): vendor and contract links on work items (BID-035).

The links themselves are tested in tests/db/test_work_item_vendor_links_api.py; here the chain:
up, down and up again while no link exists, and the downgrade refused (rule 5h) while a tenant
has one.
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

REVISION = "9035"
BEFORE = "9035-1"  # its down revision, whichever head it is re-pointed onto


async def _tables(admin_url: str) -> set[str]:
    conn = await asyncpg.connect(admin_url)
    try:
        rows = await conn.fetch(
            "SELECT tablename FROM pg_tables WHERE tablename = ANY($1::text[])",
            ["work_item_vendors", "work_item_contracts"],
        )
        return {r["tablename"] for r in rows}
    finally:
        await conn.close()


async def _forced_rls(admin_url: str) -> set[str]:
    conn = await asyncpg.connect(admin_url)
    try:
        rows = await conn.fetch(
            "SELECT relname FROM pg_class WHERE relname = ANY($1::text[])"
            " AND relrowsecurity AND relforcerowsecurity",
            ["work_item_vendors", "work_item_contracts"],
        )
        return {r["relname"] for r in rows}
    finally:
        await conn.close()


async def _a_link(admin_url: str) -> None:
    """A tenant with one work item linked to a vendor (IDs only: no procurement row needed)."""
    conn = await asyncpg.connect(admin_url)
    try:
        tenant, item = uuid.uuid4(), uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Links', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            # Skip the work item's own NOT NULL columns: the link's FK is what matters here.
            await conn.execute("SET LOCAL session_replication_role = replica")
            await conn.execute(
                "INSERT INTO work_item_vendors (id, tenant_id, work_item_id, vendor_id)"
                " VALUES ($1, $2, $3, $4)",
                uuid.uuid4(),
                tenant,
                item,
                uuid.uuid4(),
            )
    finally:
        await conn.close()


def test_9035_upgrades_downgrades_and_refuses_while_a_link_exists(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=REVISION)
    try:
        assert asyncio.run(_tables(database.admin_url)) == {
            "work_item_vendors",
            "work_item_contracts",
        }
        assert asyncio.run(_forced_rls(database.admin_url)) == {
            "work_item_vendors",
            "work_item_contracts",
        }
        db_testing.downgrade(database.migrator_url, BEFORE)  # no link yet: drops cleanly
        assert asyncio.run(_tables(database.admin_url)) == set()
        db_testing.migrate(database.migrator_url, REVISION)
        asyncio.run(_a_link(database.admin_url))
        with pytest.raises(Exception, match="linked vendors or contracts"):
            db_testing.downgrade(database.migrator_url, BEFORE)
    finally:
        db_testing.destroy(db_config, database)
