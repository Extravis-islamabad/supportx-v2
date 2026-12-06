"""Organisation's and work items' report projections (ADR-056, migration 0233).

The views run as their owner, past RLS, so each must keep to the session's tenant itself: tenant
A's report session sees none of B's rows, and with no tenant set every view reads nothing (and
never raises). The reporting role may only read them. A removed site keeps its name and nothing
else, so an old incident still names it.
"""

import uuid
from typing import Any

import asyncpg
import pytest
from sqlalchemy import select

from app.shared.reporting import projection_for
from tests.db.per_test_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import Org, World

pytestmark = [pytest.mark.db, MODULE_LOOP]
__all__ = ["module_world", "shared_world"]  # the fixture, used by name

# view -> its projection's registered name
VIEWS = {
    "rpt_organization_site": "organization.site",
    "rpt_organization_department": "organization.department",
    "rpt_organization_group": "organization.group",
    "rpt_work_items_task": "work_items.task",
    "rpt_work_items_ci_link": "work_items.ci_link",
    "rpt_work_items_asset_link": "work_items.asset_link",
}


async def _site(world: World, org: Org, name: str) -> dict[str, Any]:
    made = await world.call("POST", "/organization/sites", org, org.admin, json={"name": name})
    assert made.status_code == 201, made.text
    body: dict[str, Any] = made.json()
    return body


async def _as_report(world: World, tenant: uuid.UUID | None, sql: str) -> list[asyncpg.Record]:
    conn = await asyncpg.connect(world.db.app_url)
    try:
        async with conn.transaction():
            await conn.execute("SET LOCAL ROLE supportx_report")
            if tenant is not None:
                await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(tenant))
            return list(await conn.fetch(sql))
    finally:
        await conn.close()


async def test_each_projection_keeps_to_the_session_tenant_and_reads_nothing_unset(
    world: World,
) -> None:
    a, b = world.a, world.b
    mine = await _site(world, a, "Projected A")
    theirs = await _site(world, b, "Projected B")
    for view in VIEWS:
        assert await _as_report(world, None, f"SELECT id FROM {view}") == [], view  # noqa: S608 - fixed names
    a_sites = {
        r["id"] for r in await _as_report(world, a.tenant, "SELECT id FROM rpt_organization_site")
    }
    b_sites = {
        r["id"] for r in await _as_report(world, b.tenant, "SELECT id FROM rpt_organization_site")
    }
    assert uuid.UUID(mine["id"]) in a_sites
    assert uuid.UUID(theirs["id"]) in b_sites
    assert not a_sites & b_sites
    groups = {
        r["id"] for r in await _as_report(world, a.tenant, "SELECT id FROM rpt_organization_group")
    }
    assert {a.ga, a.gb} <= groups
    assert not groups & {b.ga, b.gb}
    # An empty setting (a pooled session after set_config(..., '')) reads nothing, never raises.
    conn = await asyncpg.connect(world.db.app_url)
    try:
        async with conn.transaction():
            await conn.execute("SET LOCAL ROLE supportx_report")
            await conn.execute("SELECT set_config('app.tenant_id', '', true)")
            assert await conn.fetchval("SELECT count(*) FROM rpt_organization_site") == 0
    finally:
        await conn.close()


async def test_a_removed_site_keeps_its_name_and_nothing_else(world: World) -> None:
    a = world.a
    site = await _site(world, a, "Closed office")
    gone = await world.call(
        "DELETE", f"/organization/sites/{site['id']}", a, a.admin,
        headers={"If-Match": f'"{site["version"]}"'},
    )  # fmt: skip
    assert gone.status_code == 204, gone.text
    [row] = await _as_report(
        world, a.tenant,
        f"SELECT name, time_zone, removed FROM rpt_organization_site WHERE id = '{site['id']}'",  # noqa: S608 - a UUID from the API
    )  # fmt: skip
    assert (row["name"], row["time_zone"], row["removed"]) == ("Closed office", None, True)


async def test_the_registered_projections_match_their_views(world: World) -> None:
    """A projection naming a column its view lacks would fail every report joining it."""
    conn = await asyncpg.connect(world.db.app_url)
    try:
        for view, name in VIEWS.items():
            projection = projection_for(name)
            columns = [c.name for c in projection.view.columns]
            assert projection.view.name == view  # type: ignore[attr-defined]  # a TableClause
            assert projection.key in columns
            assert {f.column for f in projection.fields.values()} <= set(columns), name
            async with conn.transaction():
                await conn.execute("SET LOCAL ROLE supportx_report")
                await conn.execute(
                    "SELECT set_config('app.tenant_id', $1, true)", str(world.a.tenant)
                )
                compiled = select(*projection.view.columns).limit(0)
                await conn.fetch(str(compiled.compile(compile_kwargs={"literal_binds": True})))
    finally:
        await conn.close()


async def test_the_reporting_role_reads_the_views_and_may_change_none(world: World) -> None:
    conn = await asyncpg.connect(world.db.app_url)
    try:
        barriers = await conn.fetch(
            "SELECT relname, reloptions FROM pg_class WHERE relname = ANY($1::text[])",
            list(VIEWS),
        )
        assert {r["relname"] for r in barriers} == set(VIEWS)
        assert all("security_barrier=true" in (r["reloptions"] or []) for r in barriers)
        async with conn.transaction():
            await conn.execute("SET LOCAL ROLE supportx_report")
            for view in VIEWS:
                assert await conn.fetchval("SELECT has_table_privilege($1, 'SELECT')", view), view
                for write in ("INSERT", "UPDATE", "DELETE"):
                    allowed = await conn.fetchval("SELECT has_table_privilege($1, $2)", view, write)
                    assert allowed is False, (view, write)
            # The tasks' and links' tables stay closed to the role: only the views open them.
            for base in ("work_item_tasks", "work_item_cis", "work_item_assets"):
                assert (
                    await conn.fetchval("SELECT has_table_privilege($1, 'SELECT')", base) is False
                )
    finally:
        await conn.close()
