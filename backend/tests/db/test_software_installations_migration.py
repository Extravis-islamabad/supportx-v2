"""Migration 0255 (WP-065 L4): software installations and allocations.

Up, down and up again; refused while a tenant holds an installation (rule 5h); both tables
force RLS.
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0280"  # 0255's down revision (re-pointed with it at its queue turn)
TABLES = ("software_installations", "software_allocations")


async def _state(url: str) -> dict[str, bool]:
    conn = await asyncpg.connect(url)
    try:
        rows = await conn.fetch(
            "SELECT relname, relforcerowsecurity FROM pg_class WHERE relname = ANY($1)",
            list(TABLES),
        )
        return {r["relname"]: r["relforcerowsecurity"] for r in rows}
    finally:
        await conn.close()


async def _installed(url: str) -> None:
    conn = await asyncpg.connect(url)
    try:
        tenant = uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Installs', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            kind, product, state, asset = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
            stype, title = uuid.uuid4(), uuid.uuid4()
            await conn.execute(
                "INSERT INTO asset_product_types (tenant_id, id, api_name, names, category, kind)"
                " VALUES ($1, $2, 'laptop', '{\"en\": \"Laptop\"}', 'it', 'asset')",
                tenant, kind,
            )  # fmt: skip
            await conn.execute(
                "INSERT INTO asset_products (tenant_id, id, product_type_id, name)"
                " VALUES ($1, $2, $3, 'T14')",
                tenant, product, kind,
            )  # fmt: skip
            await conn.execute(
                "INSERT INTO asset_states (tenant_id, id, code, names, category)"
                " VALUES ($1, $2, 'in_store', '{\"en\": \"In store\"}', 'in_stock')",
                tenant, state,
            )  # fmt: skip
            await conn.execute(
                "INSERT INTO assets (tenant_id, id, name, product_id, product_type_id, state_id)"
                " VALUES ($1, $2, 'T14', $3, $4, $5)",
                tenant, asset, product, kind, state,
            )  # fmt: skip
            await conn.execute(
                "INSERT INTO software_types (id, tenant_id, meaning, system)"
                " VALUES ($1, $2, 'unidentified', true)",
                stype, tenant,
            )  # fmt: skip
            await conn.execute(
                "INSERT INTO software_titles (id, tenant_id, name, type_id)"
                " VALUES ($1, $2, 'Office', $3)",
                title, tenant, stype,
            )  # fmt: skip
            await conn.execute(
                "INSERT INTO software_installations (id, tenant_id, asset_id, title_id, source)"
                " VALUES ($1, $2, $3, $4, 'manual')",
                uuid.uuid4(), tenant, asset, title,
            )  # fmt: skip
    finally:
        await conn.close()


def test_0255_up_down_up_forced_rls_and_refused_while_installed(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        db_testing.migrate(database.migrator_url, "0255")
        assert asyncio.run(_state(database.admin_url)) == dict.fromkeys(TABLES, True)
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_state(database.admin_url)) == {}
        db_testing.migrate(database.migrator_url, "0255")
        asyncio.run(_installed(database.admin_url))
        with pytest.raises(Exception, match="downgrade refused"):
            db_testing.downgrade(database.migrator_url, BEFORE)
    finally:
        db_testing.destroy(db_config, database)
