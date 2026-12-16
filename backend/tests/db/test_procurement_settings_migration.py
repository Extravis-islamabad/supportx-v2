"""Migration 0270 (D-234: purchase order numbering) never loses an admin's choice.

Up, down and up again while no tenant has saved one; a yearly counter key (`PO_2027`) is
accepted only after 0270; once a tenant has saved its numbering the downgrade is refused and
the table stays (rule 5h).
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0261"  # 0270's down revision (re-pointed with it at its queue turn)


async def _table(url: str) -> int:
    conn = await asyncpg.connect(url)
    try:
        found = await conn.fetchval(
            "SELECT count(*) FROM information_schema.tables"
            " WHERE table_name = 'procurement_settings'"
        )
        return int(found)
    finally:
        await conn.close()


async def _tenant(conn: asyncpg.Connection) -> uuid.UUID:
    tenant = uuid.uuid4()
    await conn.execute(
        "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Numbers', $2)",
        tenant,
        f"t-{tenant.hex[:12]}",
    )
    return tenant


async def _yearly_key_accepted(url: str) -> bool:
    conn = await asyncpg.connect(url)
    try:
        tenant = await _tenant(conn)
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            try:
                async with conn.transaction():
                    await conn.execute(
                        "INSERT INTO display_id_sequences (tenant_id, prefix, last_value)"
                        " VALUES ($1, 'PO_2027', 1)",
                        tenant,
                    )
            except asyncpg.CheckViolationError:
                return False
        return True
    finally:
        await conn.close()


async def _tenant_with_saved_numbering(url: str) -> None:
    conn = await asyncpg.connect(url)
    try:
        tenant = await _tenant(conn)
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            await conn.execute(
                "INSERT INTO procurement_settings (tenant_id, po_with_year, po_padding)"
                " VALUES ($1, true, 4)",
                tenant,
            )
    finally:
        await conn.close()


def test_0270_upgrades_downgrades_and_refuses_once_numbering_is_saved(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        assert asyncio.run(_table(database.admin_url)) == 0
        assert asyncio.run(_yearly_key_accepted(database.admin_url)) is False
        db_testing.migrate(database.migrator_url, "0270")
        assert asyncio.run(_table(database.admin_url)) == 1
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_table(database.admin_url)) == 0
        db_testing.migrate(database.migrator_url, "0270")
        assert asyncio.run(_yearly_key_accepted(database.admin_url)) is True
        with pytest.raises(Exception, match="downgrade refused"):  # a yearly counter exists
            db_testing.downgrade(database.migrator_url, BEFORE)
        asyncio.run(_tenant_with_saved_numbering(database.admin_url))
        with pytest.raises(Exception, match="downgrade refused"):
            db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_table(database.admin_url)) == 1
    finally:
        db_testing.destroy(db_config, database)
