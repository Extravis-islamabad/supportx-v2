"""Migration 0237's worklog view (REQ-RPT-017), built as 0233's are (lanes A and B, 12-08).

It runs as its owner, past RLS, so it keeps to the session's tenant itself: tenant A's report
session sees none of B's worklogs, and an unset or empty tenant setting reads nothing (and never
raises). It is a security barrier, the reporting role may only read it, and the worklogs' table
stays closed to that role. Up, down and up again.
"""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta

import asyncpg
import pytest

from tests.db.per_test_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import Org, World
from tooling import db_testing

pytestmark = [pytest.mark.db, MODULE_LOOP]
__all__ = ["module_world", "shared_world"]  # the fixture, used by name

VIEW = "rpt_work_items_worklog"
BEFORE = "0230"  # 0237's down revision: main's head when drafted (re-pointed with it)


async def _worklog(world: World, org: Org) -> uuid.UUID:
    item = await world.create(org, org.admin)
    worklog_id = uuid.uuid4()
    started = datetime.now(UTC) - timedelta(hours=2)
    await world.sql(
        "INSERT INTO work_item_worklogs (id, tenant_id, work_item_id, owner_id, worklog_type,"
        " started_at, ended_at, minutes) VALUES ($1, $2, $3, $4, 'fix', $5, $6, 30)",
        worklog_id,
        org.tenant,
        uuid.UUID(item["id"]),
        org.tech_a,
        started,
        started + timedelta(minutes=30),
    )
    return worklog_id


async def _as_report(world: World, tenant: str | None) -> set[uuid.UUID]:
    conn = await asyncpg.connect(world.db.app_url)
    try:
        async with conn.transaction():
            await conn.execute("SET LOCAL ROLE supportx_report")
            if tenant is not None:
                await conn.execute("SELECT set_config('app.tenant_id', $1, true)", tenant)
            return {r["id"] for r in await conn.fetch(f"SELECT id FROM {VIEW}")}  # noqa: S608 - a fixed name
    finally:
        await conn.close()


async def test_the_view_keeps_to_the_session_tenant_and_reads_nothing_unset(world: World) -> None:
    a, b = world.a, world.b
    mine = await _worklog(world, a)
    theirs = await _worklog(world, b)
    assert await _as_report(world, None) == set()
    assert await _as_report(world, "") == set()  # an empty setting: nothing, never an error
    seen_by_a = await _as_report(world, str(a.tenant))
    assert mine in seen_by_a
    assert theirs not in seen_by_a
    assert theirs in await _as_report(world, str(b.tenant))


async def test_the_reporting_role_reads_the_view_and_never_the_worklogs_table(
    world: World,
) -> None:
    conn = await asyncpg.connect(world.db.app_url)
    try:
        options = await conn.fetchval("SELECT reloptions FROM pg_class WHERE relname = $1", VIEW)
        assert "security_barrier=true" in (options or [])
        columns = {
            r["column_name"]
            for r in await conn.fetch(
                "SELECT column_name FROM information_schema.columns WHERE table_name = $1", VIEW
            )
        }
        assert {"description", "cost_rate", "draft"}.isdisjoint(columns)  # never shown
        async with conn.transaction():
            await conn.execute("SET LOCAL ROLE supportx_report")
            assert await conn.fetchval("SELECT has_table_privilege($1, 'SELECT')", VIEW)
            for write in ("INSERT", "UPDATE", "DELETE"):
                assert (
                    await conn.fetchval("SELECT has_table_privilege($1, $2)", VIEW, write) is False
                )
            assert (
                await conn.fetchval("SELECT has_table_privilege('work_item_worklogs', 'SELECT')")
                is False
            )
    finally:
        await conn.close()


async def _views(url: str) -> int:
    conn = await asyncpg.connect(url)
    try:
        return int(await conn.fetchval("SELECT count(*) FROM pg_views WHERE viewname = $1", VIEW))
    finally:
        await conn.close()


def test_0237_upgrades_and_downgrades(db_config: db_testing.DbTestConfig) -> None:
    database = db_testing.create(db_config, migrate_to=BEFORE)
    try:
        assert asyncio.run(_views(database.admin_url)) == 0
        db_testing.migrate(database.migrator_url, "0237")
        assert asyncio.run(_views(database.admin_url)) == 1
        db_testing.downgrade(database.migrator_url, BEFORE)
        assert asyncio.run(_views(database.admin_url)) == 0
        db_testing.migrate(database.migrator_url, "0237")
        assert asyncio.run(_views(database.admin_url)) == 1
    finally:
        db_testing.destroy(db_config, database)
