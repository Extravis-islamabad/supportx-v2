"""Links to the same item in MonetX (REQ-INT-047; migration 0228).

Real PostgreSQL on the incident world (two organisations per test: rule 5h), MonetX as the
in-process stand-in for the topology import. Covers:
- a connection's link templates: saved, shown, cleared; a bad one is a labelled 422 (wrong
  host, `javascript:`, unknown placeholder), also when only the address changes; audited;
- `/monitoring/links`: a CI's device link and an incident's problem link (AC1), values encoded;
- no dead link (AC2): no template, a disabled connection, or nothing mapped → absent;
- visible only: a CI or an incident the reader may not see is absent; another tenant's
  mappings are never returned (rule 5a: the table's RLS is unchanged by 0228).
"""

import uuid
from collections.abc import Sequence
from typing import Any

import httpx
import pytest

from app.modules import licensing
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_files_api import audit_actions
from tests.db.test_incidents_api import Org, World
from tests.db.test_monitoring_integrations import (
    BASE,
    _add,
    _devices,
    _given_only,
    _import,
    _run_now,
    monetx,
)
from tests.db.test_users_api import seed_users
from tests.monetx_fake import FakeMonetX

__all__ = ["module_world", "monetx", "shared_world"]  # the fixtures, re-used
pytestmark = [pytest.mark.db, MODULE_LOOP]

ADDRESS = "https://monetx.example.com"
PROBLEM = f"{ADDRESS}/problems/{{problem_id}}"
DEVICE = f"{ADDRESS}/hosts/{{host_id}}"
LINKS = "/monitoring/links"


async def _put(world: World, org: Org, connection: dict[str, Any], **over: Any) -> httpx.Response:  # noqa: ANN401 - JSON
    fresh = await world.call("GET", f"{BASE}/{connection['id']}", org, org.admin)
    assert fresh.status_code == 200, fresh.text
    body = {
        k: fresh.json()[k]
        for k in ("name", "base_url", "enabled", "problem_url_template", "device_url_template")
    }
    return await world.call(
        "PUT",
        f"{BASE}/{connection['id']}",
        org,
        org.admin,
        json=body | over,
        headers={"If-Match": fresh.headers["ETag"]},
    )


def _field_codes(response: httpx.Response) -> dict[str, str]:
    return {e["field"]: e["code"] for e in response.json().get("errors", [])}


async def _links(
    world: World,
    org: Org,
    user: uuid.UUID,
    *,
    cis: Sequence[uuid.UUID] = (),
    items: Sequence[uuid.UUID] = (),
) -> dict[str, dict[str, str]]:
    params = [("ci_ids", str(c)) for c in cis] + [("work_item_ids", str(w)) for w in items]
    found = await world.call("GET", LINKS, org, user, params=params)
    assert found.status_code == 200, found.text
    return dict(found.json())


async def _mapped(world: World, monetx: FakeMonetX, org: Org) -> tuple[dict[str, Any], Any]:
    """A connection with two imported devices (`d1`, and `a/b?c=d#e` to test encoding)."""
    monetx.devices = [
        {"id": "d1", "name": "db-01", "kind": "server"},
        {"id": "a/b?c=d#e", "name": "db-02", "kind": "server"},
    ]
    made = await _add(world, org)
    assert made.status_code == 201, made.text
    connection = dict(made.json())
    await _run_now(world, org, connection["id"])
    await _import(world, org)
    return connection, await _devices(world, org)


async def _problem_row(
    world: World, org: Org, connection_id: str, external_id: str, work_item_id: uuid.UUID
) -> None:
    await world.sql(
        "INSERT INTO monitoring_problems (id, tenant_id, connection_id, external_id, version,"
        " state, severity, decision, work_item_id, seen_at)"
        " VALUES ($1, $2, $3, $4, 1, 'open', 'major', 'created', $5, now())",
        uuid.uuid4(),
        org.tenant,
        uuid.UUID(connection_id),
        external_id,
        work_item_id,
    )


# --- the templates on the connection ----------------------------------------------------------


async def test_templates_are_saved_shown_cleared_and_audited(
    world: World, monetx: FakeMonetX
) -> None:
    del monetx
    a = world.a
    made = await _add(world, a, problem_url_template=PROBLEM, device_url_template="  ")
    assert made.status_code == 201, made.text
    out = made.json()
    assert (out["problem_url_template"], out["device_url_template"]) == (PROBLEM, None)
    changed = await _put(world, a, out, device_url_template=DEVICE)
    assert changed.status_code == 200, changed.text
    assert changed.json()["device_url_template"] == DEVICE
    assert changed.json()["version"] == out["version"] + 1
    cleared = await _put(world, a, out, problem_url_template="")
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["problem_url_template"] is None
    actions = await audit_actions(world, a)
    assert {"monitoring.connection_created", "monitoring.connection_changed"} <= set(actions)


@pytest.mark.parametrize(
    "template",
    [
        "javascript:alert(1)",
        "https://elsewhere.example.com/problems/{problem_id}",
        "https://monetx.example.com:8443/problems/{problem_id}",
        "https://user@monetx.example.com/problems/{problem_id}",
        "/problems/{problem_id}",
        "https://monetx.example.com/problems/{host_id}",
        "https://monetx.example.com/problems/{anything}",
    ],
)
async def test_a_bad_template_is_a_labelled_422(
    world: World, monetx: FakeMonetX, template: str
) -> None:
    del monetx
    refused = await _add(world, world.a, problem_url_template=template)
    assert refused.status_code == 422, refused.text
    assert _field_codes(refused) == {
        "body.problem_url_template": "monitoring_link_template_invalid"
    }


async def test_a_new_address_must_carry_its_templates_along(
    world: World, monetx: FakeMonetX
) -> None:
    del monetx
    a = world.a
    out = (await _add(world, a, device_url_template=DEVICE)).json()
    moved = await _put(world, a, out, base_url="https://moved.example.com")
    assert moved.status_code == 422, moved.text
    assert _field_codes(moved) == {"body.device_url_template": "monitoring_link_template_invalid"}
    both = await _put(
        world,
        a,
        out,
        base_url="https://moved.example.com",
        device_url_template="https://moved.example.com/h/{host_id}",
    )
    assert both.status_code == 200, both.text


# --- the links ----------------------------------------------------------------------------------


async def test_a_ci_and_an_incident_link_to_the_same_item_in_monetx(
    world: World, monetx: FakeMonetX
) -> None:
    a = world.a
    connection, devices = await _mapped(world, monetx, a)
    incident = await world.create(a, a.admin)
    await _problem_row(world, a, connection["id"], "P-42", uuid.UUID(incident["id"]))
    cis = [devices["d1"].ci_id, devices["a/b?c=d#e"].ci_id]
    items = [uuid.UUID(incident["id"])]

    # AC2: no template set yet → no link at all.
    assert await _links(world, a, a.admin, cis=cis, items=items) == {"cis": {}, "work_items": {}}

    saved = await _put(
        world, a, connection, problem_url_template=PROBLEM, device_url_template=DEVICE
    )
    assert saved.status_code == 200, saved.text
    found = await _links(world, a, a.admin, cis=cis, items=items)
    assert found["cis"] == {
        str(devices["d1"].ci_id): f"{ADDRESS}/hosts/d1",
        # Encoded: the value never adds a path segment, a query or a fragment.
        str(devices["a/b?c=d#e"].ci_id): f"{ADDRESS}/hosts/a%2Fb%3Fc%3Dd%23e",
    }
    assert found["work_items"] == {incident["id"]: f"{ADDRESS}/problems/P-42"}  # AC1

    # A disabled connection links nothing (it is no longer read).
    off = await _put(world, a, connection, enabled=False)
    assert off.status_code == 200, off.text
    assert await _links(world, a, a.admin, cis=cis, items=items) == {"cis": {}, "work_items": {}}


async def test_unmapped_and_unknown_ids_are_absent(world: World, monetx: FakeMonetX) -> None:
    a = world.a
    connection, _devices_found = await _mapped(world, monetx, a)
    await _put(world, a, connection, problem_url_template=PROBLEM, device_url_template=DEVICE)
    plain = await world.create(a, a.admin)  # an incident no problem made
    found = await _links(
        world, a, a.admin, cis=[uuid.uuid4()], items=[uuid.UUID(plain["id"]), uuid.uuid4()]
    )
    assert found == {"cis": {}, "work_items": {}}


async def test_cis_and_incidents_the_reader_may_not_see_are_absent(
    world: World, monetx: FakeMonetX
) -> None:
    a = world.a
    connection, devices = await _mapped(world, monetx, a)
    await _put(world, a, connection, problem_url_template=PROBLEM, device_url_template=DEVICE)
    incident = await world.create(a, a.admin)
    await _problem_row(world, a, connection["id"], "P-7", uuid.UUID(incident["id"]))
    cis = [devices["d1"].ci_id]
    items = [uuid.UUID(incident["id"])]

    # Sees every CI but holds no incident view: the CI's link only.
    [ci_reader] = await seed_users(world.db, a.tenant, [{"user_type": "technician"}])
    await _given_only(world, ci_reader, ["cmdb.view"])
    found = await _links(world, a, ci_reader, cis=cis, items=items)
    assert found == {"cis": {str(devices["d1"].ci_id): f"{ADDRESS}/hosts/d1"}, "work_items": {}}

    # Sees only the CIs they own (none of the imported ones): nothing.
    [owner_only] = await seed_users(world.db, a.tenant, [{"user_type": "technician"}])
    role = await world.call(
        "POST", "/roles", a, a.admin,
        json={"name": f"Own CIs {uuid.uuid4().hex[:6]}",
              "permissions": [{"permission": "cmdb.view", "scope": "own"}]},
    )  # fmt: skip
    assert role.status_code == 201, role.text
    assigned = await world.call("PUT", f"/users/{owner_only}/roles/{role.json()['id']}", a, a.admin)
    assert assigned.status_code in {200, 204}, assigned.text
    assert await _links(world, a, owner_only, cis=cis, items=items) == {
        "cis": {},
        "work_items": {},
    }

    # Without cmdb.view the route itself refuses (the health route's right).
    assert (await world.call("GET", LINKS, a, a.requester)).status_code == 403


async def test_another_tenants_mappings_are_never_returned(
    world: World, monetx: FakeMonetX
) -> None:
    a, b = world.a, world.b
    connection, devices = await _mapped(world, monetx, a)
    await _put(world, a, connection, problem_url_template=PROBLEM, device_url_template=DEVICE)
    incident = await world.create(a, a.admin)
    await _problem_row(world, a, connection["id"], "P-9", uuid.UUID(incident["id"]))
    found = await _links(
        world, b, b.admin, cis=[devices["d1"].ci_id], items=[uuid.UUID(incident["id"])]
    )
    assert found == {"cis": {}, "work_items": {}}


async def test_without_the_feature_there_are_no_links(
    world: World, monetx: FakeMonetX, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = world.a
    connection, devices = await _mapped(world, monetx, a)
    await _put(world, a, connection, device_url_template=DEVICE)
    cis = [devices["d1"].ci_id]
    assert (await _links(world, a, a.admin, cis=cis))["cis"]

    async def lapsed(_tenant: uuid.UUID, _feature: object) -> bool:
        return False

    monkeypatch.setattr(licensing, "has_feature", lapsed)
    assert await _links(world, a, a.admin, cis=cis) == {"cis": {}, "work_items": {}}


async def test_more_than_200_ids_are_refused(world: World) -> None:
    params = [("ci_ids", str(uuid.uuid4())) for _ in range(201)]
    found = await world.call("GET", LINKS, world.a, world.a.admin, params=params)
    assert found.status_code == 422, found.text
