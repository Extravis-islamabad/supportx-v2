"""Migration 0220 (knowledge article imports; WP-060 S7) never loses data.

Up, down and up again while no tenant has an import; once one does, the downgrade is refused and
the table stays (rule 5h). The `kb_import` file owner comes and goes with it.
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0218"  # 0220's down revision (re-pointed with it at its queue turn)
AFTER = "0220"


async def _state(url: str) -> tuple[int, bool]:
    """(kb_imports tables, whether file_links accepts the kb_import owner)."""
    conn = await asyncpg.connect(url)
    try:
        tables = await conn.fetchval(
            "SELECT count(*) FROM information_schema.tables WHERE table_name = 'kb_imports'"
        )
        check = await conn.fetchval(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
            " WHERE conname = 'ck_file_links_owner_type'"
        )
        return int(tables), "kb_import" in str(check)
    finally:
        await conn.close()


async def _tenant_with_an_import(url: str) -> None:
    conn = await asyncpg.connect(url)
    try:
        tenant = uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'KB imports', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            await conn.execute(
                "INSERT INTO kb_imports (tenant_id, id, mode, file_name, file_format)"
                " VALUES ($1, $2, 'create', 'a.csv', 'csv')",
                tenant,
                uuid.uuid4(),
            )
    finally:
        await conn.close()


def test_0220_upgrades_downgrades_and_refuses_while_a_tenant_has_imports(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        assert asyncio.run(_state(database.admin_url)) == (0, False)
        db_testing.migrate(database.migrator_url, AFTER)
        assert asyncio.run(_state(database.admin_url)) == (1, True)
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_state(database.admin_url)) == (0, False)
        db_testing.migrate(database.migrator_url, AFTER)
        asyncio.run(_tenant_with_an_import(database.admin_url))
        with pytest.raises(Exception, match="downgrade refused"):
            db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_state(database.admin_url)) == (1, True)
    finally:
        db_testing.destroy(db_config, database)
