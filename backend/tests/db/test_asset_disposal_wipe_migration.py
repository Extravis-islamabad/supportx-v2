"""Migration 9013 (a placeholder number; D-257): data-wipe records never lose a record.

Up, down and up again while unused; once a tenant has a wipe record the downgrade is refused and
everything stays (rule 5h). The certificate's owner type comes and goes with it.
"""

import asyncio
import uuid

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

REVISION = "9013"
# Its parent to go back to: while 9013 merges the two placeholders (0299, 9058) downgrading to
# 0299 removes 9013 only; once re-pointed (linear) this is its one down revision.
BEFORE = "0299"


async def _table(url: str) -> int:
    conn = await asyncpg.connect(url)
    try:
        found = await conn.fetchval(
            "SELECT count(*) FROM information_schema.tables"
            " WHERE table_name = 'asset_disposal_wipes'"
        )
        return int(found)
    finally:
        await conn.close()


async def _owner_type_allowed(url: str) -> bool:
    conn = await asyncpg.connect(url)
    try:
        check = await conn.fetchval(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
            " WHERE conname = 'ck_file_links_owner_type'"
        )
        return "asset_disposal_wipe" in str(check)
    finally:
        await conn.close()


async def _tenant_with_a_record(url: str) -> None:
    conn = await asyncpg.connect(url)
    try:
        tenant = uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Wipes', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            await conn.execute("SET LOCAL session_replication_role = replica")  # skip the FKs
            await conn.execute(
                "INSERT INTO asset_disposal_wipes (tenant_id, id, asset_id, method, wiped_on,"
                " wiped_by_id) VALUES ($1, $2, $3, 'overwrite', '2026-12-01', $4)",
                tenant,
                uuid.uuid4(),
                uuid.uuid4(),
                uuid.uuid4(),
            )
    finally:
        await conn.close()


async def _bad_rows_refused(url: str) -> list[str]:
    """The checks: a vendor's service without its vendor, other without a note, no person."""
    conn = await asyncpg.connect(url)
    refused: list[str] = []
    try:
        tenant = uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Checks', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        for name, method, by, vendor, note in (
            ("vendor", "vendor_service", None, None, None),
            ("note", "other", uuid.uuid4(), None, " "),
            ("person", "degauss", None, None, None),
            ("vendor_elsewhere", "overwrite", uuid.uuid4(), uuid.uuid4(), None),
            ("method", "shredded", uuid.uuid4(), None, None),
        ):
            try:
                async with conn.transaction():
                    await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
                    await conn.execute("SET LOCAL session_replication_role = replica")
                    await conn.execute(
                        "INSERT INTO asset_disposal_wipes (tenant_id, id, asset_id, method,"
                        " wiped_on, wiped_by_id, vendor_id, note)"
                        " VALUES ($1, $2, $3, $4, '2026-12-01', $5, $6, $7)",
                        tenant, uuid.uuid4(), uuid.uuid4(), method, by, vendor, note,
                    )  # fmt: skip
            except asyncpg.CheckViolationError:
                refused.append(name)
        return refused
    finally:
        await conn.close()


def test_9013_upgrades_downgrades_and_refuses_once_a_record_exists(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=REVISION)
    try:
        assert asyncio.run(_table(database.admin_url)) == 1
        assert asyncio.run(_owner_type_allowed(database.admin_url)) is True
        assert asyncio.run(_bad_rows_refused(database.admin_url)) == [
            "vendor",
            "note",
            "person",
            "vendor_elsewhere",
            "method",
        ]
        db_testing.downgrade(database.migrator_url, BEFORE)  # nothing recorded: clean
        assert asyncio.run(_table(database.admin_url)) == 0
        assert asyncio.run(_owner_type_allowed(database.admin_url)) is False
        db_testing.migrate(database.migrator_url, REVISION)
        assert asyncio.run(_table(database.admin_url)) == 1
        asyncio.run(_tenant_with_a_record(database.admin_url))
        with pytest.raises(Exception, match="downgrade refused"):
            db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_table(database.admin_url)) == 1
    finally:
        db_testing.destroy(db_config, database)
