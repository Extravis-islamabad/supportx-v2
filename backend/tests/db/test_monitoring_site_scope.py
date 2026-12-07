"""MonetX scope by site (REQ-INT-045, Release 1: sites only; customers aren't an entity yet).

Real PostgreSQL with RLS on the incident world; MonetX is the in-process stand-in and incidents
go through work items' real entry point (lane A's #647, as the connection's service account):

- AC1: health answers only for CIs the reader's site scope covers (CIs placed on sites by the
  connection's site map at import);
- AC3(b): a policy's default site is a live site of this tenant (422 `site_not_found` else);
- AC3(c): the incident's site comes from the devices' groups through the site map, else the
  policy's default; a site gone since makes the incident with no site and a labelled note; a
  later version never moves it;
- AC3(a): the unmapped-groups list names only unmapped groups, with counts, for this tenant only.
"""

import json
import uuid
from collections.abc import Iterator
from typing import Any

import httpx
import pytest

from app.core.tenancy import TenantContext
from app.modules.monitoring_integrations.service import incident_adapter, topology
from app.modules.monitoring_integrations.service.incident_port import clear_incident_entry
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_external_problems import _history, _record, _service_account, _template
from tests.db.test_files_api import audit_actions
from tests.db.test_incidents_api import Org, World, role
from tests.db.test_monitoring_problems import (
    BASE,
    _connection,
    _deliver,
    _problem,
    _rows,
    _secret,
    monetx,
)
from tests.monetx_fake import FakeMonetX

__all__ = ["module_world", "monetx", "shared_world"]  # the fixtures, used by name
pytestmark = [pytest.mark.db, MODULE_LOOP]


@pytest.fixture
def real_entry() -> Iterator[None]:
    """Work items' real entry point (the module's startup wiring)."""
    incident_adapter.register()
    yield
    clear_incident_entry()


async def _site_map(
    world: World, org: Org, connection: dict[str, Any], site_map: dict[str, str]
) -> None:
    fresh = await world.call("GET", f"{BASE}/{connection['id']}", org, org.admin)
    body = {k: fresh.json()[k] for k in ("name", "base_url", "enabled")} | {"site_map": site_map}
    changed = await world.call(
        "PUT", f"{BASE}/{connection['id']}", org, org.admin,
        json=body, headers={"If-Match": fresh.headers["ETag"]},
    )  # fmt: skip
    assert changed.status_code == 200, changed.text


async def _import(world: World, org: Org, connection: dict[str, Any]) -> None:
    asked = await world.call("POST", f"{BASE}/{connection['id']}/runs", org, org.admin)
    assert asked.status_code == 202, asked.text
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        await topology.run_tenant(session, world.app.state.settings)


async def _devices(world: World, org: Org) -> dict[str, uuid.UUID]:
    rows = await world.sql(
        "SELECT external_id, ci_id FROM monitoring_devices WHERE tenant_id = $1", org.tenant
    )
    return {r["external_id"]: r["ci_id"] for r in rows}


async def _policy(
    world: World, org: Org, connection: dict[str, Any], *, default_site: uuid.UUID | None = None
) -> uuid.UUID:
    """An enabled policy as a real service account with a real template (written directly)."""
    account = await _service_account(world, org)
    template = await _template(world, org)
    await world.sql(
        "INSERT INTO monitoring_policies (id, tenant_id, connection_id, name, rules, enabled,"
        " service_account_id, default_site_id) VALUES ($1, $2, $3, 'P', $4::jsonb, true, $5, $6)",
        uuid.uuid4(),
        org.tenant,
        uuid.UUID(connection["id"]),
        json.dumps({"template_id": str(template)}),
        account,
        default_site,
    )
    return account


async def _incident_of(world: World, org: Org, external_id: str) -> dict[str, Any]:
    row = (await _rows(world, org))[external_id]
    assert row.decision == "created", (row.decision, row.refusal_code)
    assert row.work_item_id is not None
    return await _record(world, org, row.work_item_id)


# --- AC1: health by site scope ------------------------------------------------------------------


async def test_a_site_scoped_reader_sees_health_only_for_their_sites_cis(
    world: World, monetx: FakeMonetX
) -> None:
    a = world.a
    connection = await _connection(world, a)
    await _site_map(world, a, connection, {"dc-a": str(a.s1), "dc-b": str(a.s2)})
    monetx.devices = [
        {"id": "on-a", "name": "sw-a", "kind": "switch", "group": "dc-a"},
        {"id": "on-b", "name": "sw-b", "kind": "switch", "group": "dc-b"},
    ]
    monetx.health = {"on-a": {"status": "ok"}, "on-b": {"status": "critical"}}
    await _import(world, a, connection)
    cis = await _devices(world, a)
    viewer = await role(world, a, f"Site CI viewer {uuid.uuid4().hex[:6]}", [("cmdb.view", "site")])
    put = await world.call("PUT", f"/users/{a.requester}/roles/{viewer}", a, a.admin)
    assert put.status_code == 204, put.text  # requester: a member of S1 only
    params = [("ci_ids", str(cis["on-a"])), ("ci_ids", str(cis["on-b"]))]
    seen = await world.call("GET", "/monitoring/health", a, a.requester, params=params)
    assert seen.status_code == 200, seen.text
    assert {i["ci_id"]: i["state"] for i in seen.json()["items"]} == {str(cis["on-a"]): "up"}
    everything = await world.call("GET", "/monitoring/health", a, a.admin, params=params)
    assert len(everything.json()["items"]) == 2  # both answer for an all-scope reader


# --- AC3(b): the policy's default site ----------------------------------------------------------


async def test_the_default_site_is_a_live_site_of_this_tenant(
    world: World, monetx: FakeMonetX
) -> None:
    del monetx
    a = world.a
    connection = await _connection(world, a)
    path = f"{BASE}/{connection['id']}/policy"

    async def post(site: uuid.UUID) -> httpx.Response:
        return await world.call(
            "POST", path, a, a.admin,
            json={"name": "Problems", "default_site_id": str(site)},
            headers={"Idempotency-Key": uuid.uuid4().hex},
        )  # fmt: skip

    for site in (uuid.uuid4(), world.b.s1):  # unknown, and another tenant's
        refused = await post(site)
        assert refused.status_code == 422, refused.text
        assert refused.json()["errors"][0]["code"] == "site_not_found"
        assert refused.json()["errors"][0]["field"] == "body.default_site_id"
    made = await post(a.s1)
    assert made.status_code == 201, made.text
    assert made.json()["default_site_id"] == str(a.s1)
    changed = await world.call(
        "PUT", path, a, a.admin,
        json={"name": "Problems", "default_site_id": str(a.s2)},
        headers={"If-Match": made.headers["ETag"]},
    )  # fmt: skip
    assert changed.status_code == 200, changed.text
    assert changed.json()["default_site_id"] == str(a.s2)
    stale = await world.call(
        "PUT", path, a, a.admin,
        json={"name": "Problems", "default_site_id": str(a.s1)},
        headers={"If-Match": made.headers["ETag"]},
    )  # fmt: skip
    assert stale.status_code == 409
    read = await world.call("GET", path, a, a.admin)
    assert read.json()["default_site_id"] == str(a.s2)
    actions = await audit_actions(world, a)
    assert {"monitoring.policy_created", "monitoring.policy_changed"} <= set(actions)


# --- AC3(c): the incident's site -----------------------------------------------------------------


async def test_a_problem_on_a_mapped_group_makes_its_incident_on_that_site_and_keeps_it(
    world: World, monetx: FakeMonetX, real_entry: None
) -> None:
    del real_entry
    a = world.a
    connection = await _connection(world, a)
    secret = await _secret(world, a, connection)
    await _site_map(world, a, connection, {"dc-a": str(a.s1)})
    monetx.devices = [{"id": "d1", "name": "core-sw", "kind": "switch", "group": "dc-a"}]
    await _import(world, a, connection)
    await _policy(world, a, connection, default_site=a.s2)
    answered = await _deliver(world, connection, secret, [_problem(id="P-site", device_ids=["d1"])])
    assert answered.status_code == 200, answered.text
    assert (await _incident_of(world, a, "P-site"))["site_id"] == str(a.s1)
    # A later version never moves it, even once the map points elsewhere.
    await _site_map(world, a, connection, {"dc-a": str(a.s2)})
    later = _problem(id="P-site", version=2, device_ids=["d1"], severity="critical")
    assert (await _deliver(world, connection, secret, [later])).status_code == 200
    row = (await _rows(world, a))["P-site"]
    assert row.decision == "updated"
    assert row.work_item_id is not None
    assert (await _record(world, a, row.work_item_id))["site_id"] == str(a.s1)


async def test_no_mapped_group_takes_the_policys_default_site(
    world: World, monetx: FakeMonetX, real_entry: None
) -> None:
    del monetx, real_entry
    a = world.a
    connection = await _connection(world, a)
    secret = await _secret(world, a, connection)
    await _site_map(world, a, connection, {"dc-a": str(a.s1)})
    await _policy(world, a, connection, default_site=a.s2)
    problem = _problem(id="P-default", device_ids=["nowhere"], groups=["lab"])
    assert (await _deliver(world, connection, secret, [problem])).status_code == 200
    assert (await _incident_of(world, a, "P-default"))["site_id"] == str(a.s2)


async def test_a_site_gone_since_makes_the_incident_without_a_site_and_says_so(
    world: World, monetx: FakeMonetX, real_entry: None
) -> None:
    del monetx, real_entry
    a = world.a
    connection = await _connection(world, a)
    secret = await _secret(world, a, connection)
    gone = uuid.uuid4()  # never a live site of this tenant (a removed one reads the same)
    await _site_map(world, a, connection, {"dc-gone": str(gone)})
    await _policy(world, a, connection)
    problem = _problem(id="P-gone", device_ids=[], groups=["dc-gone"])
    assert (await _deliver(world, connection, secret, [problem])).status_code == 200
    incident = await _incident_of(world, a, "P-gone")  # never refused
    assert incident["site_id"] is None
    notes = await _history(world, a, uuid.UUID(incident["id"]))
    assert ("external_problem", "site_unknown", "integration") in notes


# --- AC3(a): unmapped groups --------------------------------------------------------------------


async def _problems_by_sql(
    world: World, org: Org, connection: dict[str, Any], groups: list[list[str]]
) -> None:
    for i, names in enumerate(groups):
        await world.sql(
            "INSERT INTO monitoring_problems (id, tenant_id, connection_id, external_id, version,"
            " state, severity, groups, decision, seen_at)"
            " VALUES ($1, $2, $3, $4, 1, 'open', 'major', $5::jsonb, 'no_policy', now())",
            uuid.uuid4(),
            org.tenant,
            uuid.UUID(connection["id"]),
            f"U-{i}",
            json.dumps(names),
        )


async def test_unmapped_groups_lists_only_unmapped_ones_with_counts(
    world: World, monetx: FakeMonetX
) -> None:
    a = world.a
    connection = await _connection(world, a)
    await _site_map(world, a, connection, {"dc-a": str(a.s1)})
    monetx.devices = [
        {"id": "x1", "name": "x1", "kind": "server", "group": "dc-a"},
        {"id": "x2", "name": "x2", "kind": "server", "group": "lab"},
        {"id": "x3", "name": "x3", "kind": "server", "group": "lab"},
    ]
    await _import(world, a, connection)
    await _problems_by_sql(world, a, connection, [["edge", "lab"], ["dc-a"], ["edge"]])
    path = f"{BASE}/{connection['id']}/unmapped-groups"
    listed = await world.call("GET", path, a, a.admin)
    assert listed.status_code == 200, listed.text
    assert listed.json() == [
        {"name": "lab", "devices": 2, "problems": 1},
        {"name": "edge", "devices": 0, "problems": 2},
    ]
    assert (await world.call("GET", path, a, a.requester)).status_code == 403  # manage only


async def test_another_tenants_groups_are_never_listed(world: World, monetx: FakeMonetX) -> None:
    a, b = world.a, world.b
    theirs = await _connection(world, a)
    monetx.devices = [{"id": "secret", "name": "s", "kind": "server", "group": "a-only"}]
    await _import(world, a, theirs)
    await _problems_by_sql(world, a, theirs, [["a-problem"]])
    mine = await _connection(world, b)
    other = await world.call("GET", f"{BASE}/{theirs['id']}/unmapped-groups", b, b.admin)
    assert other.status_code == 404
    own = await world.call("GET", f"{BASE}/{mine['id']}/unmapped-groups", b, b.admin)
    assert own.status_code == 200, own.text
    assert own.json() == []
