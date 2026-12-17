"""Migration 0275 (WP-065 L3): software_licences.receipt_key and its unique index.

Up, down and up again; once a tenant holds a licence a receipt made, the downgrade is refused
(rule 5h) and the column stays.
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0254"  # 0275's down revision (re-pointed with it at its queue turn)


async def _has_column(url: str) -> bool:
    conn = await asyncpg.connect(url)
    try:
        found = await conn.fetchval(
            "SELECT count(*) FROM information_schema.columns"
            " WHERE table_name = 'software_licences' AND column_name = 'receipt_key'"
        )
        return bool(found)
    finally:
        await conn.close()


async def _received_licence(url: str) -> None:
    """A tenant with a title, a built-in type and a licence a receipt made."""
    conn = await asyncpg.connect(url)
    try:
        tenant = uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Receipts', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            kind, software_type, title = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
            await conn.execute(
                "INSERT INTO software_licence_types (id, tenant_id, code, system, tracked_by,"
                " allowance) VALUES ($1, $2, 'volume', true, 'computer', 'volume')",
                kind,
                tenant,
            )
            await conn.execute(
                "INSERT INTO software_types (id, tenant_id, meaning, system)"
                " VALUES ($1, $2, 'unidentified', true)",
                software_type,
                tenant,
            )
            await conn.execute(
                "INSERT INTO software_titles (id, tenant_id, name, type_id)"
                " VALUES ($1, $2, 'Office', $3)",
                title,
                tenant,
                software_type,
            )
            await conn.execute(
                "INSERT INTO software_licences (id, tenant_id, display_id, title_id,"
                " licence_type_id, quantity, receipt_key) VALUES ($1, $2, 'LIC-1', $3, $4, 5, $5)",
                uuid.uuid4(),
                tenant,
                title,
                kind,
                str(uuid.uuid4()),
            )
    finally:
        await conn.close()


def test_0275_up_down_up_and_refused_while_a_receipt_made_a_licence(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        db_testing.migrate(database.migrator_url, "0275")
        assert asyncio.run(_has_column(database.admin_url))
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert not asyncio.run(_has_column(database.admin_url))
        db_testing.migrate(database.migrator_url, "0275")
        asyncio.run(_received_licence(database.admin_url))
        with pytest.raises(Exception, match="downgrade refused"):
            db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_has_column(database.admin_url))
    finally:
        db_testing.destroy(db_config, database)
