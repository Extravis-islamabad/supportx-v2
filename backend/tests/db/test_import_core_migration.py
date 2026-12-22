"""Migration 0269 (the shared import core, ADR-061) runs up, down and up again (lane B, #988).

Its downgrade drops the import tables and restores two check constraints (file links' owner
types, and files' sources without `import`), so it refuses while any tenant has an import:
a run, a file linked to a run, or a file whose source is `import` (rule 5h). The behaviour of
imports themselves is tested in tests/db/test_import_core.py and test_import_scheduling.py.
"""

import asyncio
import re
import uuid
from collections.abc import Iterator
from pathlib import Path

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

REVISION = "0269"
_SOURCE = Path(__file__).resolve().parents[2] / "migrations/versions/0269_import_core.py"
# Read from the migration itself: it is re-pointed to main's head at its queue turn.
_FOUND = re.search(r'^down_revision[^=]*=\s*"(\d+)"', _SOURCE.read_text(), re.MULTILINE)
assert _FOUND is not None
BEFORE = _FOUND.group(1)


@pytest.fixture
def before(db_config: db_testing.DbTestConfig) -> Iterator[db_testing.ThrowawayDatabase]:
    """A throwaway database migrated to just before 0269."""
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        yield database
    finally:
        db_testing.destroy(db_config, database)


async def _an_import_file(migrator_url: str) -> None:
    """A tenant whose only import trace is one file with source `import` (no run, no link)."""
    tenant = uuid.uuid4()
    conn = await asyncpg.connect(migrator_url)
    try:
        async with conn.transaction():
            await conn.execute(
                "INSERT INTO tenants (id, name, slug, status)"
                " VALUES ($1, 'Importer', $2, 'active')",
                tenant,
                f"importer-{tenant.hex[:8]}",
            )
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            file_id = uuid.uuid4()
            await conn.execute(
                "INSERT INTO files (id, tenant_id, name, size, sha256, content_type, kind, state,"
                " data_key_id, object_key, stored_size, source)"
                " VALUES ($1, $2, 'import.csv', 1, $3, 'text/csv', 'other', 'clean', $4, $5, 1,"
                " 'import')",
                file_id,
                tenant,
                bytes(32),
                uuid.uuid4(),
                f"{tenant}/{file_id}",
            )
    finally:
        await conn.close()


async def _state(migrator_url: str) -> tuple[bool, bool]:
    """Whether import_runs exists, and whether files' source check allows 'import'."""
    conn = await asyncpg.connect(migrator_url)
    try:
        runs = await conn.fetchval("SELECT to_regclass('public.import_runs') IS NOT NULL")
        check = await conn.fetchval(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'ck_files_source'"
        )
        return bool(runs), "'import'" in (check or "")
    finally:
        await conn.close()


def test_0269_upgrades_downgrades_and_upgrades_again_while_unused(
    before: db_testing.ThrowawayDatabase,
) -> None:
    db_testing.migrate(before.migrator_url, REVISION)
    assert asyncio.run(_state(before.migrator_url)) == (True, True)
    db_testing.downgrade(before.migrator_url, BEFORE)
    assert asyncio.run(_state(before.migrator_url)) == (False, False)  # 0156's list again
    db_testing.migrate(before.migrator_url, REVISION)
    assert asyncio.run(_state(before.migrator_url)) == (True, True)


def test_0269_downgrade_refuses_while_a_file_has_the_import_source(
    before: db_testing.ThrowawayDatabase,
) -> None:
    """The restored files check would refuse that row: the downgrade stops first, labelled."""
    db_testing.migrate(before.migrator_url, REVISION)
    asyncio.run(_an_import_file(before.migrator_url))
    with pytest.raises(Exception, match="downgrade refused"):
        db_testing.downgrade(before.migrator_url, BEFORE)
    # Nothing was dropped or restored: the import tables and the 'import' source are still there.
    assert asyncio.run(_state(before.migrator_url)) == (True, True)
