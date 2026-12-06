"""Migration 0224: catalog audience rules (REQ-CAT-015), expand only.

The downgrade refuses (rule 5h) while any tenant limits an item or category to an audience, as
dropping the rules would open those items to everyone; without a live rule it goes back cleanly.
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db


async def _rule(admin_url: str) -> uuid.UUID:
    conn = await asyncpg.connect(admin_url)
    try:
        tenant, rule = uuid.uuid4(), uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Audience', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        await conn.execute(
            "INSERT INTO catalog_audience_rules (id, tenant_id, target_kind, target_id, effect,"
            " principal_kind, principal_id) VALUES ($1, $2, 'item', $3, 'include', 'site', $4)",
            rule,
            tenant,
            uuid.uuid4(),
            uuid.uuid4(),
        )
        return rule
    finally:
        await conn.close()


async def _retire(admin_url: str, rule: uuid.UUID) -> None:
    conn = await asyncpg.connect(admin_url)
    try:
        await conn.execute(
            "UPDATE catalog_audience_rules SET deleted_at = now() WHERE id = $1", rule
        )
    finally:
        await conn.close()


def test_the_downgrade_refuses_while_an_item_is_limited_to_an_audience(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to="0224")
    try:
        rule = asyncio.run(_rule(database.admin_url))
        with pytest.raises(Exception, match="limits catalog items"):
            db_testing.downgrade(database.migrator_url, "0222")
        asyncio.run(_retire(database.admin_url, rule))
        db_testing.downgrade(database.migrator_url, "0222")
    finally:
        db_testing.destroy(db_config, database)
