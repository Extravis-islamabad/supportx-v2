"""Migration 0284 (WP-065 item 44): file_links may name a contract as its owner.

It starts from the check its parent left (the 0269 lesson, lane B 12-22): the BEFORE list is read
from the migration itself and compared with the database before upgrading, so a re-point never
drops a value. Up, down and up again: the owner check admits 'contract' only once upgraded, and
keeps every earlier owner type. (The downgrade's refusal while a contract holds a file needs a
stored file with its data key, so it is covered by review, not by this test, as 0279's.)
"""

import asyncio
import importlib.util
import re
from pathlib import Path

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

_SOURCE = Path(__file__).resolve().parents[2] / "migrations/versions/0284_contract_documents.py"
# Read from the migration itself: it is re-pointed to main's head at its queue turn.
_FOUND = re.search(r'^down_revision[^=]*=\s*"(\d+)"', _SOURCE.read_text(), re.MULTILINE)
assert _FOUND is not None
BEFORE = _FOUND.group(1)
_SPEC = importlib.util.spec_from_file_location("migration_0284", _SOURCE)
assert _SPEC is not None
assert _SPEC.loader is not None
_MIGRATION = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MIGRATION)


def _listed(check: str) -> frozenset[str]:
    """The quoted values a check lists ("owner_type IN ('a', 'b')" -> {a, b})."""
    return frozenset(re.findall(r"'([^']+)'", check))


EARLIER = _listed(_MIGRATION.OWNER_TYPES_BEFORE)


async def _check(url: str) -> str:
    conn = await asyncpg.connect(url)
    try:
        return str(
            await conn.fetchval(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
                " WHERE conname = 'ck_file_links_owner_type'"
            )
        )
    finally:
        await conn.close()


def test_0284_admits_a_contract_owner_up_down_up(db_config: db_testing.DbTestConfig) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        assert "'contract'" not in asyncio.run(_check(database.admin_url))
        db_testing.migrate(database.migrator_url, "0284")
        after = asyncio.run(_check(database.admin_url))
        assert "'contract'" in after
        assert all(f"'{kind}'" in after for kind in EARLIER)
        db_testing.downgrade(database.migrator_url, BEFORE)
        down = asyncio.run(_check(database.admin_url))
        assert "'contract'" not in down
        assert all(f"'{kind}'" in down for kind in EARLIER)  # the downgrade keeps them too
        db_testing.migrate(database.migrator_url, "0284")
        again = asyncio.run(_check(database.admin_url))
        assert "'contract'" in again
        assert all(f"'{kind}'" in again for kind in EARLIER)
    finally:
        db_testing.destroy(db_config, database)


def test_0284_starts_from_the_check_its_parent_left(db_config: db_testing.DbTestConfig) -> None:
    """Its BEFORE list is the owner check as the chain left it, whatever file numbers say."""
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        assert _listed(asyncio.run(_check(database.admin_url))) == EARLIER
        assert _listed(_MIGRATION.OWNER_TYPES_AFTER) == EARLIER | {"contract"}
    finally:
        db_testing.destroy(db_config, database)
