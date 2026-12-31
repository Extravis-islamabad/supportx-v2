"""Migration 9008 (WP-065 B8, placeholder number): vendor scorecards come and go, up, down, up.

9008 rewrites no existing check, so there is no parent list to guard. Its downgrade drops the
snapshots even with rows: they are derived data the next run computes again (the migration's
docstring), so that case needs no refusal test.
"""

import asyncio
import re
from pathlib import Path

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

REVISION = "9008"
_SOURCE = Path(__file__).resolve().parents[2] / "migrations/versions/9008_vendor_scorecards.py"
# Read from the migration itself: it is re-pointed to main's head at its queue turn.
_FOUND = re.search(r'^down_revision[^=]*=\s*"(\d+)"', _SOURCE.read_text(), re.MULTILINE)
assert _FOUND is not None
BEFORE = _FOUND.group(1)


async def _table(url: str) -> tuple[bool, bool]:
    """Whether the table exists, and whether RLS is forced on it."""
    conn = await asyncpg.connect(url)
    try:
        found = await conn.fetchval("SELECT to_regclass('public.vendor_scorecards') IS NOT NULL")
        forced = await conn.fetchval(
            "SELECT relforcerowsecurity FROM pg_class WHERE relname = 'vendor_scorecards'"
        )
        return bool(found), bool(forced)
    finally:
        await conn.close()


def test_9008_up_down_up(db_config: db_testing.DbTestConfig) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        assert asyncio.run(_table(database.admin_url)) == (False, False)
        db_testing.migrate(database.migrator_url, REVISION)
        assert asyncio.run(_table(database.admin_url)) == (True, True)
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_table(database.admin_url)) == (False, False)
        db_testing.migrate(database.migrator_url, REVISION)
        assert asyncio.run(_table(database.admin_url)) == (True, True)
    finally:
        db_testing.destroy(db_config, database)
