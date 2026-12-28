"""Migration 0286 (WP-065 B6): contract lines and their uses come and go, up, down and up.

0286 rewrites no existing check, so there is no parent list to guard. Its downgrade refuses
while any tenant has a contract line (rule 5h): that needs a whole contract with its type,
vendor and owner, so it is covered by review, as 0284's and 0285's row cases are.
"""

import asyncio
import re
from pathlib import Path

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

REVISION = "0286"
_SOURCE = Path(__file__).resolve().parents[2] / "migrations/versions/0286_contract_lines.py"
# Read from the migration itself: it is re-pointed to main's head at its queue turn.
_FOUND = re.search(r'^down_revision[^=]*=\s*"(\d+)"', _SOURCE.read_text(), re.MULTILINE)
assert _FOUND is not None
BEFORE = _FOUND.group(1)


async def _tables(url: str) -> tuple[bool, bool, bool]:
    """Whether both tables exist, and whether RLS is forced on the lines."""
    conn = await asyncpg.connect(url)
    try:
        lines = await conn.fetchval("SELECT to_regclass('public.contract_lines') IS NOT NULL")
        uses = await conn.fetchval("SELECT to_regclass('public.contract_line_uses') IS NOT NULL")
        forced = await conn.fetchval(
            "SELECT relforcerowsecurity FROM pg_class WHERE relname = 'contract_lines'"
        )
        return bool(lines), bool(uses), bool(forced)
    finally:
        await conn.close()


def test_0286_up_down_up(db_config: db_testing.DbTestConfig) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        assert asyncio.run(_tables(database.admin_url)) == (False, False, False)
        db_testing.migrate(database.migrator_url, REVISION)
        assert asyncio.run(_tables(database.admin_url)) == (True, True, True)
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_tables(database.admin_url)) == (False, False, False)
        db_testing.migrate(database.migrator_url, REVISION)
        assert asyncio.run(_tables(database.admin_url)) == (True, True, True)
    finally:
        db_testing.destroy(db_config, database)
