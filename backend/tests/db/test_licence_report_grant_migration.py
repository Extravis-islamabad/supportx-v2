"""Migration 9012 (a placeholder number): the reporting role reads licences (BID-058).

Up: the role may read exactly the columns the licence source reads, never a key column. Down:
the grants go back.
"""

import asyncio

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

REVISION = "9012"
BEFORE = "9012-1"  # its down revision, whichever head it is re-pointed onto
CHECKS = (
    ("software_licences", "quantity", True),
    ("software_licences", "purchase_cost", True),
    ("software_licences", "keys_sealed", False),
    ("software_licences", "key_count", False),
    ("software_licences", "receipt_key", False),
    ("software_licences", "description", False),
    ("software_allocations", "released_at", True),
    ("software_installations", "licence_key_hint", False),
    ("software_titles", "name", False),
)


async def _privileges(admin_url: str) -> dict[tuple[str, str], bool]:
    conn = await asyncpg.connect(admin_url)
    try:
        found: dict[tuple[str, str], bool] = {}
        for table, column, _ in CHECKS:
            found[(table, column)] = bool(
                await conn.fetchval(
                    "SELECT has_column_privilege('supportx_report', $1, $2, 'SELECT')",
                    table,
                    column,
                )
            )
        return found
    finally:
        await conn.close()


def test_9012_grants_the_source_columns_only_and_takes_them_back(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=REVISION)
    try:
        after = asyncio.run(_privileges(database.admin_url))
        assert after == {(t, c): want for t, c, want in CHECKS}
        db_testing.downgrade(database.migrator_url, BEFORE)
        before = asyncio.run(_privileges(database.admin_url))
        assert not any(before.values())
    finally:
        db_testing.destroy(db_config, database)
