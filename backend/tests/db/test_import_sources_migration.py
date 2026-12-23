"""Migration 0283 (WP-065 I1; ADR-059): import sources.

Up, down and up again; the table forces RLS and the app may read, add and change rows (soft
delete only); refused while a tenant has a source (rule 5h). 0283 rewrites no shared CHECK, and
the guard proves it: the checks other migrations keep rewriting (file links' owner types, files'
sources) stay exactly as its parent left them, through up, down and up (the 0269 lesson, #988).
"""

import asyncio
import re
import uuid
from pathlib import Path

import asyncpg
import pytest

from tooling import db_testing

pytestmark = pytest.mark.db

_SOURCE = Path(__file__).resolve().parents[2] / "migrations/versions/0283_import_sources.py"
# Read from the migration itself: it is re-pointed onto main's head at its queue turn.
_FOUND = re.search(r'^down_revision[^=]*=\s*"(\d+)"', _SOURCE.read_text(), re.MULTILINE)
assert _FOUND is not None
BEFORE = _FOUND.group(1)
SHARED_CHECKS = ("ck_file_links_owner_type", "ck_files_source")


async def _checks(url: str) -> dict[str, str | None]:
    conn = await asyncpg.connect(url)
    try:
        return {
            name: await conn.fetchval(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = $1", name
            )
            for name in SHARED_CHECKS
        }
    finally:
        await conn.close()


async def _app_grants(url: str) -> set[str]:
    conn = await asyncpg.connect(url)
    try:
        rows = await conn.fetch(
            "SELECT privilege_type FROM information_schema.role_table_grants"
            " WHERE table_name = 'import_sources' AND grantee = 'supportx_app'"
        )
        return {r["privilege_type"] for r in rows}
    finally:
        await conn.close()


async def _forced(url: str) -> bool | None:
    conn = await asyncpg.connect(url)
    try:
        found = await conn.fetchval(
            "SELECT relforcerowsecurity FROM pg_class WHERE relname = 'import_sources'"
        )
        return None if found is None else bool(found)
    finally:
        await conn.close()


async def _a_source(url: str, *, schedule: int | None = 60) -> None:
    conn = await asyncpg.connect(url)
    try:
        tenant = uuid.uuid4()
        await conn.execute(
            "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Sources', $2)",
            tenant,
            f"t-{tenant.hex[:12]}",
        )
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            await conn.execute(
                "INSERT INTO import_sources (id, tenant_id, name, connector, target,"
                " schedule_minutes, service_identity_id) VALUES ($1, $2, 'EPM', 'rest',"
                " 'assets.asset', $3, $4)",
                uuid.uuid4(), tenant, schedule, uuid.uuid4(),
            )  # fmt: skip
    finally:
        await conn.close()


def test_0283_up_down_up_forced_rls_and_refused_while_held(
    db_config: db_testing.DbTestConfig,
) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        parent = asyncio.run(_checks(database.admin_url))
        assert all(parent.values()), parent  # both exist at the parent
        db_testing.migrate(database.migrator_url, "0283")
        assert asyncio.run(_checks(database.admin_url)) == parent
        assert asyncio.run(_forced(database.admin_url)) is True
        assert asyncio.run(_app_grants(database.admin_url)) == {"SELECT", "INSERT", "UPDATE"}
        with pytest.raises(asyncpg.CheckViolationError):
            asyncio.run(_a_source(database.admin_url, schedule=30))  # hourly at most
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_forced(database.admin_url)) is None
        assert asyncio.run(_checks(database.admin_url)) == parent
        db_testing.migrate(database.migrator_url, "0283")
        assert asyncio.run(_checks(database.admin_url)) == parent
        asyncio.run(_a_source(database.admin_url))
        with pytest.raises(Exception, match="downgrade refused"):
            db_testing.downgrade(database.migrator_url, BEFORE)
    finally:
        db_testing.destroy(db_config, database)
