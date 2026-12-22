"""Migration 0269 (the shared import core, ADR-061) runs up, down and up again (lane B, #988).

Its downgrade drops the import tables and restores two check constraints (file links' owner
types, and files' sources without `import`), so it refuses while any tenant has an import:
a run, a file linked to a run, or a file whose source is `import` (rule 5h). The behaviour of
imports themselves is tested in tests/db/test_import_core.py and test_import_scheduling.py.
"""

import asyncio
import importlib.util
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
_SPEC = importlib.util.spec_from_file_location("migration_0269", _SOURCE)
assert _SPEC is not None
assert _SPEC.loader is not None
_MIGRATION = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MIGRATION)


def _listed(check: str) -> frozenset[str]:
    """The quoted values a check lists ("owner_type IN ('a', 'b')" -> {a, b})."""
    return frozenset(re.findall(r"'([^']+)'", check))


# The two checks 0269 rewrites, and what its own lists say each should be before and after it.
CHECKS = {
    "ck_file_links_owner_type": (
        _listed(_MIGRATION.OWNER_TYPES_BEFORE),
        _listed(_MIGRATION.OWNER_TYPES_AFTER),
    ),
    "ck_files_source": (
        _listed(_MIGRATION.FILE_SOURCES_BEFORE),
        _listed(_MIGRATION.FILE_SOURCES_AFTER),
    ),
}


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


async def _live(migrator_url: str) -> dict[str, frozenset[str]]:
    """What each check 0269 rewrites lists in the database now."""
    conn = await asyncpg.connect(migrator_url)
    try:
        found: dict[str, frozenset[str]] = {}
        for name in CHECKS:
            check = await conn.fetchval(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = $1", name
            )
            found[name] = _listed(check or "")
        return found
    finally:
        await conn.close()


def _expected(after: bool) -> dict[str, frozenset[str]]:
    return {name: lists[1] if after else lists[0] for name, lists in CHECKS.items()}


def test_0269_starts_from_the_checks_its_parent_left(
    before: db_testing.ThrowawayDatabase,
) -> None:
    """Its BEFORE lists are the checks as the chain left them, whatever file numbers say.

    Re-pointing 0269 to main's head put later migrations before it (0279 added
    'software_licence' to the owner types; lane B, 12-22). A list taken from an older parent
    would drop such a value on upgrade and downgrade alike.
    """
    assert asyncio.run(_live(before.migrator_url)) == _expected(after=False)


async def _a_licence_document(migrator_url: str) -> uuid.UUID:
    """A tenant with one file linked to a software licence (0279's owner type)."""
    tenant = uuid.uuid4()
    conn = await asyncpg.connect(migrator_url)
    try:
        async with conn.transaction():
            await conn.execute(
                "INSERT INTO tenants (id, name, slug, status)"
                " VALUES ($1, 'Licensee', $2, 'active')",
                tenant,
                f"licensee-{tenant.hex[:8]}",
            )
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            file_id, link_id = uuid.uuid4(), uuid.uuid4()
            await conn.execute(
                "INSERT INTO files (id, tenant_id, name, size, sha256, content_type, kind, state,"
                " data_key_id, object_key, stored_size, source)"
                " VALUES ($1, $2, 'agreement.pdf', 1, $3, 'application/pdf', 'other', 'clean',"
                " $4, $5, 1, 'ui')",
                file_id,
                tenant,
                bytes(32),
                uuid.uuid4(),
                f"{tenant}/{file_id}",
            )
            await conn.execute(
                # As the licence service links a document: its record is the licence itself.
                "INSERT INTO file_links (id, tenant_id, file_id, owner_type, owner_id,"
                " record_type, record_id) VALUES ($1, $2, $3, 'software_licence', $4,"
                " 'software_licence', $4)",
                link_id,
                tenant,
                file_id,
                uuid.uuid4(),
            )
        return tenant
    finally:
        await conn.close()


async def _licence_links(migrator_url: str, tenant: uuid.UUID) -> int:
    conn = await asyncpg.connect(migrator_url)
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            return int(
                await conn.fetchval(
                    "SELECT count(*) FROM file_links WHERE tenant_id = $1"
                    " AND owner_type = 'software_licence'",
                    tenant,
                )
            )
    finally:
        await conn.close()


def test_a_licence_document_survives_0269_up_down_and_up(
    before: db_testing.ThrowawayDatabase,
) -> None:
    """0279's 'software_licence' links stay valid through 0269 both ways (lane B, 12-22)."""
    tenant = asyncio.run(_a_licence_document(before.migrator_url))
    db_testing.migrate(before.migrator_url, REVISION)
    assert asyncio.run(_licence_links(before.migrator_url, tenant)) == 1
    db_testing.downgrade(before.migrator_url, BEFORE)
    assert asyncio.run(_licence_links(before.migrator_url, tenant)) == 1
    db_testing.migrate(before.migrator_url, REVISION)
    assert asyncio.run(_licence_links(before.migrator_url, tenant)) == 1


def test_0269_upgrades_downgrades_and_upgrades_again_while_unused(
    before: db_testing.ThrowawayDatabase,
) -> None:
    db_testing.migrate(before.migrator_url, REVISION)
    assert asyncio.run(_state(before.migrator_url)) == (True, True)
    assert asyncio.run(_live(before.migrator_url)) == _expected(after=True)
    db_testing.downgrade(before.migrator_url, BEFORE)
    assert asyncio.run(_state(before.migrator_url)) == (False, False)  # 0156's list again
    # Every owner type and source the parent had is back, none lost (software_licence included).
    assert asyncio.run(_live(before.migrator_url)) == _expected(after=False)
    db_testing.migrate(before.migrator_url, REVISION)
    assert asyncio.run(_state(before.migrator_url)) == (True, True)
    assert asyncio.run(_live(before.migrator_url)) == _expected(after=True)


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
