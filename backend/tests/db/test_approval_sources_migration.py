"""Migration 0243 (approval sources) can run again after it stopped mid-way (lane B's #898 review).

The index is built CONCURRENTLY in an autocommit block, which commits the columns and checks
before the version stamp. A run that stops there leaves them in place with the database still at
0242; the next upgrade must finish, leaving each column, check and index exactly once. Then down
and up again.
"""

import asyncio

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

BEFORE = "0242"  # 0243's down revision
TABLE = "work_item_approvals"
COLUMNS = ("source_kind", "source_role", "source_ref")
CHECKS = ("source_kind_code", "source_role_kind", "source_ref_kind")
INDEX = "ix_wia_tenant_approver_state"


async def _shape(url: str) -> tuple[int, int, int, str]:
    """(columns, checks, valid indexes) of 0243 found, and the version stamp."""
    conn = await asyncpg.connect(url)
    try:
        columns = await conn.fetchval(
            "SELECT count(*) FROM information_schema.columns WHERE table_name = $1"
            " AND column_name = ANY($2::text[])",
            TABLE,
            list(COLUMNS),
        )
        checks = await conn.fetchval(
            "SELECT count(*) FROM pg_constraint WHERE conname = ANY($1::text[])",
            [f"ck_{TABLE}_{c}" for c in CHECKS],
        )
        indexes = await conn.fetchval(
            "SELECT count(*) FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid"
            " WHERE c.relname = $1 AND i.indisvalid",
            INDEX,
        )
        version = await conn.fetchval("SELECT version_num FROM alembic_version")
        return int(columns), int(checks), int(indexes), str(version)
    finally:
        await conn.close()


async def _stopped_before_the_stamp(url: str) -> None:
    """As if the build stopped: the columns and checks committed, no index, not stamped."""
    conn = await asyncpg.connect(url)
    try:
        await conn.execute(f"DROP INDEX IF EXISTS {INDEX}")
        await conn.execute("UPDATE alembic_version SET version_num = $1", BEFORE)
    finally:
        await conn.close()


def test_0243_reruns_after_stopping_before_its_stamp_then_down_and_up(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        db_testing.migrate(database.migrator_url, "0243")
        assert asyncio.run(_shape(database.admin_url)) == (3, 3, 1, "0243")
        asyncio.run(_stopped_before_the_stamp(database.admin_url))
        assert asyncio.run(_shape(database.admin_url)) == (3, 3, 0, BEFORE)
        db_testing.migrate(database.migrator_url, "0243")  # the rerun finishes it
        assert asyncio.run(_shape(database.admin_url)) == (3, 3, 1, "0243")
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_shape(database.admin_url)) == (0, 0, 0, BEFORE)
        db_testing.migrate(database.migrator_url, "0243")
        assert asyncio.run(_shape(database.admin_url)) == (3, 3, 1, "0243")
    finally:
        db_testing.destroy(db_config, database)
