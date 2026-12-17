"""Migration 0276 (WP-065 B3-1): goods receipts never lose a delivery.

Up, down and up again while no tenant has a receipt; the separation setting arrives ON for every
tenant; once a tenant has a receipt the downgrade is refused and the tables stay (rule 5h).
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

REVISION = "0276"
BEFORE = "0275"  # 0276's down revision (re-pointed at its queue turn)


async def _tables(url: str) -> int:
    conn = await asyncpg.connect(url)
    try:
        found = await conn.fetchval(
            "SELECT count(*) FROM information_schema.tables"
            " WHERE table_name IN ('po_receipts', 'po_receipt_lines')"
        )
        return int(found)
    finally:
        await conn.close()


async def _separation_default(url: str) -> object:
    conn = await asyncpg.connect(url)
    try:
        return await conn.fetchval(
            "SELECT column_default FROM information_schema.columns"
            " WHERE table_name = 'procurement_settings' AND column_name = 'receive_separation'"
        )
    finally:
        await conn.close()


async def _tenant_with_a_receipt(url: str) -> None:
    """A tenant, a user, a vendor, an ordered order, and one receipt of one line."""
    conn = await asyncpg.connect(url)
    try:
        tenant, user, vendor, order, line, receipt = (uuid.uuid4() for _ in range(6))
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Store', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        await conn.execute(
            "INSERT INTO users (id, tenant_id, display_name, first_name, user_type)"
            " VALUES ($1, $2, 'Omar', 'Omar', 'technician')",
            user,
            tenant,
        )
        await conn.execute(
            "INSERT INTO vendors (id, tenant_id, name) VALUES ($1, $2, 'Dell')", vendor, tenant
        )
        await conn.execute(
            "INSERT INTO purchase_orders (id, tenant_id, display_id, title, vendor_id,"
            " requester_id, currency, status) VALUES ($1, $2, 'PO-1', 'Laptops', $3, $4, 'PKR',"
            " 'partly_received')",
            order,
            tenant,
            vendor,
            user,
        )
        await conn.execute(
            "INSERT INTO purchase_order_lines (id, tenant_id, purchase_order_id, position, kind,"
            " item_text, quantity, received_quantity) VALUES ($1, $2, $3, 1, 'asset',"
            " 'Latitude', 20, 5)",
            line,
            tenant,
            order,
        )
        await conn.execute(
            "INSERT INTO po_receipts (id, tenant_id, purchase_order_id, display_id, received_by)"
            " VALUES ($1, $2, $3, 'RCV-1', $4)",
            receipt,
            tenant,
            order,
            user,
        )
        await conn.execute(
            "INSERT INTO po_receipt_lines (id, tenant_id, receipt_id, purchase_order_line_id,"
            " quantity) VALUES ($1, $2, $3, $4, 5)",
            uuid.uuid4(),
            tenant,
            receipt,
            line,
        )
    finally:
        await conn.close()


def test_0276_upgrades_downgrades_and_refuses_once_goods_are_received(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        assert asyncio.run(_tables(database.admin_url)) == 0
        db_testing.migrate(database.migrator_url, REVISION)
        assert asyncio.run(_tables(database.admin_url)) == 2
        assert asyncio.run(_separation_default(database.admin_url)) == "true"
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_tables(database.admin_url)) == 0
        db_testing.migrate(database.migrator_url, REVISION)
        asyncio.run(_tenant_with_a_receipt(database.admin_url))
        with pytest.raises(Exception, match="downgrade refused"):
            db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_tables(database.admin_url)) == 2
    finally:
        db_testing.destroy(db_config, database)
