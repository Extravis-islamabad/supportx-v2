"""Migration 0277 (WP-065): receipt keys on assets and consumable movements.

Up, down and up again; once a tenant holds an asset a receipt made, the downgrade is refused
(rule 5h) and the columns stay.
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0276"  # 0277's down revision (re-pointed with it at its queue turn)


async def _columns(url: str) -> int:
    conn = await asyncpg.connect(url)
    try:
        return int(
            await conn.fetchval(
                "SELECT count(*) FROM information_schema.columns"
                " WHERE table_name IN ('assets', 'asset_consumable_movements')"
                " AND column_name IN ('receipt_key', 'purchase_order_line_id', 'receipt_unit')"
            )
        )
    finally:
        await conn.close()


async def _received_asset(url: str) -> None:
    """A tenant with an asset a receipt made."""
    conn = await asyncpg.connect(url)
    try:
        tenant, kind, product, state = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Received', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            await conn.execute(
                "INSERT INTO asset_product_types (tenant_id, id, api_name, names, category, kind)"
                " VALUES ($1, $2, 'laptop', '{\"en\": \"Laptop\"}', 'it', 'asset')",
                tenant,
                kind,
            )
            await conn.execute(
                "INSERT INTO asset_products (tenant_id, id, product_type_id, name)"
                " VALUES ($1, $2, $3, 'T14')",
                tenant,
                product,
                kind,
            )
            await conn.execute(
                "INSERT INTO asset_states (tenant_id, id, code, names, category)"
                " VALUES ($1, $2, 'in_store', '{\"en\": \"In store\"}', 'in_stock')",
                tenant,
                state,
            )
            await conn.execute(
                "INSERT INTO assets (tenant_id, id, name, product_id, product_type_id, state_id,"
                " receipt_key, purchase_order_line_id, receipt_unit)"
                " VALUES ($1, $2, 'T14', $3, $4, $5, $6, $7, 1)",
                tenant,
                uuid.uuid4(),
                product,
                kind,
                state,
                str(uuid.uuid4()),
                uuid.uuid4(),
            )
    finally:
        await conn.close()


def test_0277_up_down_up_and_refused_while_a_receipt_made_an_asset(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        db_testing.migrate(database.migrator_url, "0277")
        assert asyncio.run(_columns(database.admin_url)) == 5
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_columns(database.admin_url)) == 0
        db_testing.migrate(database.migrator_url, "0277")
        asyncio.run(_received_asset(database.admin_url))
        with pytest.raises(Exception, match="downgrade refused"):
            db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_columns(database.admin_url)) == 5
    finally:
        db_testing.destroy(db_config, database)
