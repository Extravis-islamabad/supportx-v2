"""People imports: a manager who is a later row of the same file (REQ-ADM-013 AC2).

- A row whose manager is in a later row still gets its manager once that row is in.
- A manager neither in the tenant nor in the file is the row's `user_not_found`, as before.
- A manager whose own row failed: the person is in, without a manager, and the row says
  `user_not_found` on `manager_id`.
- Never overwrites: a person who already has a different manager keeps them, and the row says
  `manager_not_changed`; the same manager again is no problem (a resumed import).
- Only this import's own rows: a refused row's person is never touched.

The people world of test_people_api.py; imports run as the consumers worker runs them.
"""

from typing import Any

from app.core.tenancy import TenantContext
from app.modules.identity_access.service.people_import import _link_one
from tests.db import test_people_api
from tests.db.test_people_api import World, _database, _run_imports

world = test_people_api.world  # the people world fixture, reused


async def _person(world: World, email: str) -> dict[str, Any]:
    found = await world.call("GET", "/users", world.a, params={"q": email})
    (row,) = found.json()["items"]
    return dict(row)


async def _import(world: World, csv: bytes) -> dict[str, Any]:
    started = await world.call(
        "POST", "/people-imports", world.a, params={"name": "people.csv"}, content=csv
    )
    assert started.status_code == 201, started.text
    await _run_imports(world)
    job = await world.call("GET", f"/people-imports/{started.json()['id']}", world.a)
    return dict(job.json())


async def test_req_adm_013_ac2_a_manager_in_a_later_row_is_linked(world: World) -> None:
    org = world.a
    keeper = (await world.person(org, email="keeper@a.test")).json()
    kept = (await world.person(org, email="kept@a.test", manager_id=keeper["id"])).json()
    csv = (
        b"First name,Email,Manager\n"
        b"Rana,rana@a.test,boss@a.test\n"  # 2: the manager is row 4
        b"Kept,kept@a.test,boss@a.test\n"  # 3: has one already; the later-row link keeps it
        b"Boss,boss@a.test,\n"  # 4
        b"Lone,lone@a.test,ghost@a.test\n"  # 5: nowhere: refused, as before
        b"Kid,kid@a.test,failing@a.test\n"  # 6: the manager's own row fails
        b",failing@a.test,\n"  # 7: no first name: refused
    )
    job = await _import(world, csv)
    assert job["status"] == "done", job
    assert {(p["row"], p["field"], p["code"]) for p in job["problems"]} == {
        (3, "manager_id", "manager_not_changed"),
        (5, "manager_id", "user_not_found"),
        (6, "manager_id", "user_not_found"),
        (7, "first_name", "required"),
    }
    boss = await _person(world, "boss@a.test")
    rana = await world.call("GET", f"/users/{(await _person(world, 'rana@a.test'))['id']}", org)
    assert rana.json()["manager_id"] == boss["id"]
    kid = await world.call("GET", f"/users/{(await _person(world, 'kid@a.test'))['id']}", org)
    assert kid.json()["manager_id"] is None
    still = await world.call("GET", f"/users/{kept['id']}", org)
    assert still.json()["manager_id"] == keeper["id"]  # never overwritten
    lone = await world.call("GET", "/users", org, params={"q": "lone@a.test"})
    assert lone.json()["items"] == []  # the refused row created nobody

    # A resumed import links again: the manager already set is the file's, so no problem.
    database = _database(world)
    try:
        async with database.tenant_session(TenantContext(org.tenant, org.admin)) as session:
            again = await _link_one(session, {"email": "rana@a.test", "manager": "boss@a.test"})
            other = await _link_one(session, {"email": "rana@a.test", "manager": "kid@a.test"})
    finally:
        await database.dispose()
    assert (again, other) == (None, "manager_not_changed")
