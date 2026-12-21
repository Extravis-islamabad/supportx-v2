"""Migration 0280 (item 44): contract terms and clauses never lose what people wrote.

Up, down and up again while empty; once a contract has terms the downgrade is refused (rule 5h).
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

REVISION = "0280"
BEFORE = "0276"  # 0280's down revision now (re-pointed at its queue turn)


async def _columns(url: str) -> set[str]:
    conn = await asyncpg.connect(url)
    try:
        rows = await conn.fetch(
            "SELECT column_name FROM information_schema.columns"
            " WHERE table_name = 'contracts' AND column_name IN ('terms', 'clauses')"
        )
        return {r["column_name"] for r in rows}
    finally:
        await conn.close()


async def _contract_with_terms(url: str) -> None:
    conn = await asyncpg.connect(url)
    try:
        tenant, owner, vendor, kind, contract = (uuid.uuid4() for _ in range(5))
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Terms', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        await conn.execute(
            "INSERT INTO users (id, tenant_id, display_name, first_name, user_type)"
            " VALUES ($1, $2, 'Omar', 'Omar', 'technician')",
            owner,
            tenant,
        )
        await conn.execute(
            "INSERT INTO vendors (id, tenant_id, name) VALUES ($1, $2, 'Dell')", vendor, tenant
        )
        await conn.execute(
            "INSERT INTO contract_types (id, tenant_id, api_name) VALUES ($1, $2, 'warranty')",
            kind,
            tenant,
        )
        await conn.execute(
            "INSERT INTO contracts (id, tenant_id, display_id, name, type_id, vendor_id, owner_id,"
            " term, starts_on, currency, terms)"
            " VALUES ($1, $2, 'CON-1', 'Warranty', $3, $4, $5, 'open', '2027-01-01', 'PKR',"
            " '<p>Terms</p>')",
            contract,
            tenant,
            kind,
            vendor,
            owner,
        )
    finally:
        await conn.close()


def test_0280_upgrades_downgrades_and_refuses_once_terms_are_written(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        assert asyncio.run(_columns(database.admin_url)) == set()
        db_testing.migrate(database.migrator_url, REVISION)
        assert asyncio.run(_columns(database.admin_url)) == {"terms", "clauses"}
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_columns(database.admin_url)) == set()
        db_testing.migrate(database.migrator_url, REVISION)
        asyncio.run(_contract_with_terms(database.admin_url))
        with pytest.raises(Exception, match="downgrade refused"):
            db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_columns(database.admin_url)) == {"terms", "clauses"}
    finally:
        db_testing.destroy(db_config, database)
