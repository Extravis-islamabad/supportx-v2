"""Migration 9007 (a placeholder number): an asset's hostname, MAC and IP (BID-007), expand only.

The upgrade adds three nullable columns (the IP as inet) and a MAC index; the downgrade refuses
(rule 5h) while any tenant has one set, as dropping them would lose it, and with none it drops
them cleanly.
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

REVISION = "9007"
BEFORE = "9007-1"  # its down revision, whichever head it is re-pointed onto
COLUMNS = ("hostname", "mac_address", "ip_address")


async def _asset_with_a_mac(url: str) -> uuid.UUID:
    """A tenant with one asset holding a MAC (seeded as 0293's migration test seeds one)."""
    conn = await asyncpg.connect(url)
    try:
        tenant, kind, product, state, asset = (uuid.uuid4() for _ in range(5))
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Devices', $2)",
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
                " VALUES ($1, $2, $3, 'X1')",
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
                " mac_address, ip_address) VALUES ($1, $2, 'Laptop 1', $3, $4, $5,"
                " 'aa:bb:cc:dd:ee:0f', '10.0.4.17')",
                tenant,
                asset,
                product,
                kind,
                state,
            )
            # The IP column is inet: the database refuses text that is no address at all.
            with pytest.raises(asyncpg.InvalidTextRepresentationError):
                async with conn.transaction():
                    await conn.execute(
                        "UPDATE assets SET ip_address = 'laptop' WHERE tenant_id = $1", tenant
                    )
        return tenant
    finally:
        await conn.close()


async def _clear(url: str, tenant: uuid.UUID) -> None:
    conn = await asyncpg.connect(url)
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            await conn.execute(
                "UPDATE assets SET mac_address = NULL, ip_address = NULL WHERE tenant_id = $1",
                tenant,
            )
    finally:
        await conn.close()


async def _columns(admin_url: str) -> dict[str, str]:
    conn = await asyncpg.connect(admin_url)
    try:
        rows = await conn.fetch(
            "SELECT column_name, data_type FROM information_schema.columns"
            " WHERE table_name = 'assets' AND column_name = ANY($1::text[])",
            list(COLUMNS),
        )
        return {r["column_name"]: r["data_type"] for r in rows}
    finally:
        await conn.close()


async def _view_columns(admin_url: str) -> set[str]:
    conn = await asyncpg.connect(admin_url)
    try:
        rows = await conn.fetch(
            "SELECT column_name FROM information_schema.columns"
            " WHERE table_name = 'rpt_assets_asset' AND column_name = ANY($1::text[])",
            list(COLUMNS),
        )
        return {r["column_name"] for r in rows}
    finally:
        await conn.close()


def test_the_identity_is_kept_and_the_downgrade_refuses_while_an_asset_has_one(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=REVISION)
    try:
        assert asyncio.run(_columns(database.admin_url)) == {
            "hostname": "character varying",
            "mac_address": "character varying",
            "ip_address": "inet",
        }
        assert asyncio.run(_view_columns(database.admin_url)) == set(COLUMNS)
        tenant = asyncio.run(_asset_with_a_mac(database.admin_url))
        with pytest.raises(Exception, match="hostname, MAC or IP"):
            db_testing.downgrade(database.migrator_url, BEFORE)
        asyncio.run(_clear(database.admin_url, tenant))
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_columns(database.admin_url)) == {}
        assert asyncio.run(_view_columns(database.admin_url)) == set()
    finally:
        db_testing.destroy(db_config, database)
