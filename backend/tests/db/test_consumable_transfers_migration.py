"""Migration 9032 (a placeholder number): consumable transfers between sites (BID-032).

The transfers themselves are tested in tests/db/test_consumable_transfers.py; here the chain:
the kind and sign CHECKs as rewritten (and 0130's text back on the way down), the downgrade
clean with no transfer, and refused (rule 5h) while a tenant has one.
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

REVISION = "9032"
BEFORE = "9032-1"  # its down revision, whichever head it is re-pointed onto
NAMES = ("ck_asset_consumable_movements_kind", "ck_asset_consumable_movements_sign")


async def _checks(admin_url: str) -> dict[str, str]:
    conn = await asyncpg.connect(admin_url)
    try:
        rows = await conn.fetch(
            "SELECT conname, pg_get_constraintdef(oid) AS body FROM pg_constraint"
            " WHERE conname = ANY($1::text[])",
            list(NAMES),
        )
        return {r["conname"]: r["body"] for r in rows}
    finally:
        await conn.close()


async def _a_transfer_row(admin_url: str) -> None:
    """One tenant with one transfer movement (IDs only: the row's own rules are what count)."""
    conn = await asyncpg.connect(admin_url)
    try:
        tenant = uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Moves', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            await conn.execute("SET LOCAL session_replication_role = replica")  # skip the FKs
            await conn.execute(
                "INSERT INTO asset_consumable_movements (tenant_id, id, consumable_id, stock_id,"
                " kind, quantity, balance_after, happened_on, transfer_id)"
                " VALUES ($1, $2, $3, $4, 'transfer', -2, 3, current_date, $5)",
                tenant,
                uuid.uuid4(),
                uuid.uuid4(),
                uuid.uuid4(),
                uuid.uuid4(),
            )
    finally:
        await conn.close()


def test_9032_rewrites_the_checks_and_refuses_down_while_a_transfer_exists(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=REVISION)
    try:
        after = asyncio.run(_checks(database.admin_url))
        assert "'transfer'" in after["ck_asset_consumable_movements_kind"]
        assert "transfer_id IS NOT NULL" in after["ck_asset_consumable_movements_sign"]
        db_testing.downgrade(database.migrator_url, BEFORE)  # no transfer: clean
        before = asyncio.run(_checks(database.admin_url))
        assert "'transfer'" not in before["ck_asset_consumable_movements_kind"]
        assert "transfer" not in before["ck_asset_consumable_movements_sign"]
        db_testing.migrate(database.migrator_url, REVISION)
        asyncio.run(_a_transfer_row(database.admin_url))
        with pytest.raises(Exception, match="stock transfers"):
            db_testing.downgrade(database.migrator_url, BEFORE)
    finally:
        db_testing.destroy(db_config, database)
