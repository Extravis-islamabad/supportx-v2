"""Migration 0278 (WP-065 B2): approval limits never lose an admin's choice or a decision.

Up, down and up again while unused; `rejected` is allowed only after 0278; once a tenant has a
limit the downgrade is refused and the table stays (rule 5h).
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

REVISION = "0278"
BEFORE = "0277"  # 0278's down revision now (re-pointed at its queue turn)


async def _table(url: str) -> int:
    conn = await asyncpg.connect(url)
    try:
        found = await conn.fetchval(
            "SELECT count(*) FROM information_schema.tables WHERE table_name = 'po_approval_limits'"
        )
        return int(found)
    finally:
        await conn.close()


async def _rejected_allowed(url: str) -> bool:
    """Whether the status check accepts 'rejected' (read from the constraint's definition)."""
    conn = await asyncpg.connect(url)
    try:
        definition = await conn.fetchval(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
            " WHERE conname = 'ck_purchase_orders_status_code'"
        )
        return "'rejected'" in str(definition)
    finally:
        await conn.close()


async def _tenant_with_a_limit(url: str) -> None:
    conn = await asyncpg.connect(url)
    try:
        tenant = uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Limits', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        await conn.execute(
            "INSERT INTO po_approval_limits (tenant_id, id, position, currency, min_total, stages)"
            " VALUES ($1, $2, 1, 'PKR', 0, '[]'::jsonb)",
            tenant,
            uuid.uuid4(),
        )
    finally:
        await conn.close()


def test_0278_upgrades_downgrades_and_refuses_once_a_limit_exists(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        assert asyncio.run(_table(database.admin_url)) == 0
        assert asyncio.run(_rejected_allowed(database.admin_url)) is False
        db_testing.migrate(database.migrator_url, REVISION)
        assert asyncio.run(_table(database.admin_url)) == 1
        assert asyncio.run(_rejected_allowed(database.admin_url)) is True
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_table(database.admin_url)) == 0
        assert asyncio.run(_rejected_allowed(database.admin_url)) is False
        db_testing.migrate(database.migrator_url, REVISION)
        asyncio.run(_tenant_with_a_limit(database.admin_url))
        with pytest.raises(Exception, match="downgrade refused"):
            db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_table(database.admin_url)) == 1
    finally:
        db_testing.destroy(db_config, database)
