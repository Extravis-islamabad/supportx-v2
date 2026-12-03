"""Migration 0225: request limits per catalog item (REQ-CAT-022), expand only.

The downgrade refuses (rule 5h) while any item has a limit, as dropping the columns would lift
it silently; with none, it goes back cleanly.
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db


async def _limited(admin_url: str, *, lift: bool = False) -> None:
    conn = await asyncpg.connect(admin_url)
    try:
        if lift:
            await conn.execute(
                "UPDATE catalog_items SET request_limit = NULL, request_limit_days = NULL,"
                " over_limit = NULL"
            )
            return
        tenant = uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Limits', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        await conn.execute(
            "INSERT INTO catalog_items (id, tenant_id, names, request_limit, request_limit_days,"
            " over_limit) VALUES ($1, $2, '{\"en\": \"Laptop\"}'::jsonb, 1, 365, 'refuse')",
            uuid.uuid4(),
            tenant,
        )
    finally:
        await conn.close()


def test_the_downgrade_refuses_while_an_item_has_a_request_limit(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to="0225")
    try:
        asyncio.run(_limited(database.admin_url))
        with pytest.raises(Exception, match="request limits"):
            db_testing.downgrade(database.migrator_url, "0222")
        asyncio.run(_limited(database.admin_url, lift=True))
        db_testing.downgrade(database.migrator_url, "0222")
    finally:
        db_testing.destroy(db_config, database)
