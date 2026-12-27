"""D-226: desks (ESM) are hidden for the POC behind the release flag `esm`, off by default.

Real PostgreSQL and the real app. While the flag is off the desk writes answer 404 `not_found`
(to a caller the route doesn't exist yet) and a group can only sit on the IT desk; nothing is
deleted, and the desk list stays readable (records keep their desk, reports name it). With the
flag on, the same group moves to another desk as before.
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import asyncpg
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.core.tenancy import SESSION_RESOLVER_STATE
from app.main import create_app
from conftest import make_settings
from tests.db.test_access_api import fake_session, make_org, problem
from tests.db.test_people_api import FakeAuth, World
from tooling.db_testing import ThrowawayDatabase


@asynccontextmanager
async def esm_world(migrated_db: ThrowawayDatabase, *, esm: bool) -> AsyncIterator[World]:
    """The people tests' world, with the `esm` release flag set as given."""
    flags = {"esm": True} if esm else {}
    app = create_app(make_settings(database_url=migrated_db.app_url, release_flags=flags))
    async with app.router.lifespan_context(app):
        setattr(app.state, SESSION_RESOLVER_STATE, fake_session)
        auth = FakeAuth()
        app.state.auth = auth
        transport = ASGITransport(app=app, raise_app_exceptions=False)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            yield World(
                client,
                migrated_db,
                await make_org(migrated_db, "Alpha"),
                await make_org(migrated_db, "Beta"),
                app,
                auth,
            )


@pytest_asyncio.fixture
async def hidden(migrated_db: ThrowawayDatabase) -> AsyncIterator[World]:
    async with esm_world(migrated_db, esm=False) as built:
        yield built


@pytest_asyncio.fixture
async def shown(migrated_db: ThrowawayDatabase) -> AsyncIterator[World]:
    async with esm_world(migrated_db, esm=True) as built:
        yield built


async def _hr_desk(world: World, tenant: uuid.UUID) -> uuid.UUID:
    """A second desk made earlier (as an install with ESM on would have), by SQL."""
    desk = uuid.uuid4()
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        await conn.execute(
            "INSERT INTO desks (id, tenant_id, code, labels) VALUES ($1, $2, 'hr', '{}'::jsonb)",
            desk,
            tenant,
        )
    finally:
        await conn.close()
    return desk


async def _move_group(world: World, desk: uuid.UUID) -> tuple[int, str]:
    org = world.a
    made = await world.call("POST", "/organization/groups", org, json={"name": "People team"})
    assert made.status_code == 201, made.text
    group = made.json()
    moved = await world.call(
        "PATCH",
        f"/organization/groups/{group['id']}",
        org,
        json={"desk_id": str(desk)},
        headers={"If-Match": f'"{group["version"]}"'},
    )
    if moved.status_code == 200:
        return 200, str(moved.json()["desk_id"])
    code = problem(moved)[1] if moved.status_code != 422 else moved.json()["errors"][0]["code"]
    return moved.status_code, code


async def test_desk_writes_are_not_found_while_esm_is_hidden(hidden: World) -> None:
    org = hidden.a
    added = await hidden.call("POST", "/organization/desks", org, json={"code": "hr"})
    assert problem(added) == (404, "not_found")
    desk = await _hr_desk(hidden, org.tenant)
    changed = await hidden.call(
        "PATCH",
        f"/organization/desks/{desk}",
        org,
        json={"disabled": True},
        headers={"If-Match": '"0"'},
    )
    assert problem(changed) == (404, "not_found")
    # Nothing is deleted and the list stays readable: the made-earlier desk is still there.
    listed = await hidden.call("GET", "/organization/desks", org)
    assert listed.status_code == 200, listed.text
    assert str(desk) in {d["id"] for d in listed.json()}


async def test_a_group_stays_on_the_it_desk_while_esm_is_hidden(hidden: World) -> None:
    desk = await _hr_desk(hidden, hidden.a.tenant)
    assert await _move_group(hidden, desk) == (422, "desk_not_found")


async def test_with_esm_shown_a_group_moves_to_another_desk(shown: World) -> None:
    desk = await _hr_desk(shown, shown.a.tenant)
    assert await _move_group(shown, desk) == (200, str(desk))
