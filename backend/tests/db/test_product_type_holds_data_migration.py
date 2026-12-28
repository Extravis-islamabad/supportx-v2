"""Migration 9058 (a placeholder number): product types say whether they store data (D-257).

Up: the nullable column. Down: refused while any type has set it (rule 5h), else clean.
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

REVISION = "9058"
BEFORE = "9058-1"  # its down revision, whichever head it is re-pointed onto


async def _has_column(admin_url: str) -> bool:
    conn = await asyncpg.connect(admin_url)
    try:
        return bool(
            await conn.fetchval(
                "SELECT count(*) FROM information_schema.columns"
                " WHERE table_name = 'asset_product_types' AND column_name = 'holds_data'"
            )
        )
    finally:
        await conn.close()


async def _a_type_that_says(admin_url: str) -> None:
    conn = await asyncpg.connect(admin_url)
    try:
        tenant = uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Wipes', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            await conn.execute("SET LOCAL session_replication_role = replica")  # skip the FKs
            await conn.execute(
                "INSERT INTO asset_product_types (tenant_id, id, api_name, names, category, kind,"
                " holds_data) VALUES ($1, $2, 'wipe_laptop', '{\"en\": \"Laptop\"}', 'it',"
                " 'asset', true)",
                tenant,
                uuid.uuid4(),
            )
    finally:
        await conn.close()


def test_9058_adds_the_column_and_refuses_down_while_a_type_has_set_it(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=REVISION)
    try:
        assert asyncio.run(_has_column(database.admin_url))
        db_testing.downgrade(database.migrator_url, BEFORE)  # nothing set: clean
        assert not asyncio.run(_has_column(database.admin_url))
        db_testing.migrate(database.migrator_url, REVISION)
        asyncio.run(_a_type_that_says(database.admin_url))
        with pytest.raises(Exception, match="store data"):
            db_testing.downgrade(database.migrator_url, BEFORE)
    finally:
        db_testing.destroy(db_config, database)
