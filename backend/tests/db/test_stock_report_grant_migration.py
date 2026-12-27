"""Migration 0295: the reporting role reads consumable stock levels (VMQA-87), grant only.

The upgrade lets supportx_report SELECT exactly the granted columns of the three stock tables
and nothing else of them (no barcode, cost, comment, location or people to notify); the
downgrade takes the grants back.
"""

import asyncio

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0295-1"  # 0295's down revision, whichever head it is re-pointed onto
GRANTED = {
    "asset_consumables": {"id", "tenant_id", "product_id", "deleted_at"},
    "asset_consumable_stocks": {
        "id",
        "tenant_id",
        "consumable_id",
        "site_id",
        "quantity",
        "low_alerted_at",
        "deleted_at",
    },
    "asset_stock_rules": {"id", "tenant_id", "product_id", "site_id", "min_quantity", "deleted_at"},
}


async def _readable(url: str) -> dict[str, set[str]]:
    conn = await asyncpg.connect(url)
    try:
        rows = await conn.fetch(
            "SELECT table_name, column_name FROM information_schema.column_privileges"
            " WHERE grantee = 'supportx_report' AND privilege_type = 'SELECT'"
            " AND table_name = ANY($1::text[])",
            list(GRANTED),
        )
    finally:
        await conn.close()
    found: dict[str, set[str]] = {t: set() for t in GRANTED}
    for row in rows:
        found[row["table_name"]].add(row["column_name"])
    return found


def test_0295_grants_only_the_stock_columns_and_takes_them_back(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to="0295")
    try:
        assert asyncio.run(_readable(database.admin_url)) == GRANTED
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_readable(database.admin_url)) == {t: set() for t in GRANTED}
    finally:
        db_testing.destroy(db_config, database)
