"""Migration 0264 (cost centres, WP-065 B7; D-231): its data step and its guarded downgrade.

Seeded by SQL with app.tenant_id set (the downgrade-tests note): assets naming cost centres in
free text, spelt differently. The data step folds case and spaces at the ends only, runs again
without change, and the downgrade drops cleanly while untouched, refusing once an admin entered
a cost centre (the coordinator, 2026-12-15).
"""

import asyncio
import importlib
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0253"  # 0264's down revision (re-pointed with it at its queue turn)
MIGRATION = importlib.import_module("migrations.versions.0264_cost_centres")


async def _seed(url: str, texts: list[str | None]) -> uuid.UUID:
    conn = await asyncpg.connect(url)
    try:
        tenant, kind, product, state = (uuid.uuid4() for _ in range(4))
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Costs', $2)",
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
            for number, text in enumerate(texts):
                await conn.execute(
                    "INSERT INTO assets (tenant_id, id, name, product_id, product_type_id,"
                    " state_id, cost_centre) VALUES ($1, $2, $3, $4, $5, $6, $7)",
                    tenant,
                    uuid.uuid4(),
                    f"Laptop {number}",
                    product,
                    kind,
                    state,
                    text,
                )
        return tenant
    finally:
        await conn.close()


async def _as_tenant(url: str, tenant: uuid.UUID, sql: str) -> list[asyncpg.Record]:
    conn = await asyncpg.connect(url)
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            return list(await conn.fetch(sql))
    finally:
        await conn.close()


async def _execute(url: str, sql: str) -> None:
    conn = await asyncpg.connect(url)
    try:
        await conn.execute(sql)
    finally:
        await conn.close()


def test_0264_folds_texts_once_and_its_downgrade_guards_what_admins_entered(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        url = database.admin_url
        tenant = asyncio.run(_seed(url, ["IT", " it ", "I.T.", None, "Finance"]))
        db_testing.migrate(database.migrator_url, "0264")
        centres = asyncio.run(
            _as_tenant(url, tenant, "SELECT code, names, origin FROM cost_centres ORDER BY 1")
        )
        # Trimmed and case-folded only: "IT" and " it " are one, "I.T." another (never guessed).
        assert sorted(c["code"].lower() for c in centres) == ["finance", "i.t.", "it"]
        assert {c["origin"] for c in centres} == {"migrated"}
        linked = asyncio.run(
            _as_tenant(
                url,
                tenant,
                "SELECT a.cost_centre, c.code FROM assets a"
                " LEFT JOIN cost_centres c ON c.id = a.cost_centre_id ORDER BY 1",
            )
        )
        for row in linked:
            if row["cost_centre"] is None:
                assert row["code"] is None
            else:
                assert row["code"].lower() == row["cost_centre"].strip().lower()
        # The data step again changes nothing (idempotent).
        asyncio.run(_execute(url, MIGRATION._FILL))  # noqa: SLF001 - the migration's own step
        again = asyncio.run(_as_tenant(url, tenant, "SELECT count(*) AS n FROM cost_centres"))
        assert again[0]["n"] == 3
        # Untouched: the downgrade drops cleanly, and up again rebuilds the same.
        db_testing.downgrade(database.migrator_url, BEFORE)
        db_testing.migrate(database.migrator_url, "0264")
        rebuilt = asyncio.run(_as_tenant(url, tenant, "SELECT count(*) AS n FROM cost_centres"))
        assert rebuilt[0]["n"] == 3
        # An admin gave one an owner: the downgrade refuses, naming the tenant (rule 5h).
        asyncio.run(
            _as_tenant(
                url, tenant, "UPDATE cost_centres SET origin = 'admin' WHERE code = 'Finance'"
            )
        )
        with pytest.raises(Exception, match=str(tenant)):
            db_testing.downgrade(database.migrator_url, BEFORE)
    finally:
        db_testing.destroy(db_config, database)
