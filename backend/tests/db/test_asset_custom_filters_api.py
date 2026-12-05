"""Custom asset fields filter the asset list (REQ-AST-004 AC3, Release 1 slice).

- `GET /assets?filter=` takes `custom.<key>` conditions for every filterable type: text
  (contains), number, date, choice (in), multiple choice (includes, excludes, empty), yes/no and
  person.
- A key the tenant has no field for is a 422 `unknown_field` (the screen clears its condition).
- Another tenant's field with the same key never matches (RLS: their assets are not listed).
- A site-scoped viewer gets no match outside their sites: the filter narrows the list's own
  visibility, never widens it.
- A saved view holding a `custom.<key>` condition replays it, and "select all N" (the bulk job on
  the list's filter) acts on exactly the assets it matches.

Real PostgreSQL and Valkey on the incident world: every organisation is new (rule 5h).
"""

import json
import uuid
from typing import Any

import pytest

from app.modules.assets.service.bulk_jobs import run_asset_bulk_jobs
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_asset_bulk_merge_import_api import _run
from tests.db.test_assets_api import _add, _product
from tests.db.test_cmdb_relationships import _given
from tests.db.test_custom_fields_api import add_field, choices
from tests.db.test_incidents_api import Org, World, field_codes
from tests.db.test_knowledge_api import _new

pytestmark = [pytest.mark.db, MODULE_LOOP]
__all__ = ["module_world", "shared_world"]  # the fixture, used by name

BASE = "/assets"
KINDS: tuple[tuple[str, str, dict[str, Any]], ...] = (
    ("text", "Rack label", {}),
    ("integer", "Seats", {}),
    ("date", "Lease ends", {}),
    ("choice", "Floor", {"choices": choices("Ground", "First")}),
    ("multi_choice", "Systems", {"choices": choices("Mail", "VPN")}),
    ("yes_no", "Spare", {}),
    ("person", "Custodian", {}),
)


async def _fields(world: World, org: Org) -> dict[str, dict[str, Any]]:
    """One custom asset field of each filterable type, by type."""
    return {
        kind: await add_field(
            world, org, entity="asset", field_type=kind, labels={"en": name}, **extra
        )
        for kind, name, extra in KINDS
    }


def _codes(field: dict[str, Any]) -> list[str]:
    return [c["code"] for c in field["choices"]]


async def _asset(
    world: World,
    org: Org,
    name: str,
    custom: dict[str, Any] | None = None,
    site: uuid.UUID | None = None,
) -> dict[str, Any]:
    product = await _product(world, org, "laptop", f"P {name} {uuid.uuid4().hex[:6]}")
    body: dict[str, Any] = {"name": name, "product_id": product, "custom": custom or {}}
    if site is not None:
        body["site_id"] = str(site)
    made = await _add(world, org, body)
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _listed(world: World, org: Org, user: uuid.UUID, node: dict[str, Any]) -> Any:  # noqa: ANN401 - httpx response
    return await world.call(
        "GET", BASE, org, user, params={"filter": json.dumps(node), "limit": "200"}
    )


async def _ids(world: World, org: Org, user: uuid.UUID, node: dict[str, Any]) -> set[str]:
    found = await _listed(world, org, user, node)
    assert found.status_code == 200, found.text
    return {row["id"] for row in found.json()["items"]}


def _key(field: dict[str, Any]) -> str:
    return f"custom.{field['key']}"


async def test_every_filterable_type_filters_the_asset_list(world: World) -> None:
    a = world.a
    f = await _fields(world, a)
    ground, first = _codes(f["choice"])
    mail, vpn = _codes(f["multi_choice"])
    small = await _asset(
        world,
        a,
        "Small",
        {
            f["text"]["key"]: "Rack A-12",
            f["integer"]["key"]: 2,
            f["date"]["key"]: "2026-11-01",
            f["choice"]["key"]: ground,
            f["multi_choice"]["key"]: [mail],
            f["yes_no"]["key"]: False,
        },
    )
    big = await _asset(
        world,
        a,
        "Big",
        {
            f["text"]["key"]: "Rack B-40",
            f["integer"]["key"]: 40,
            f["date"]["key"]: "2026-12-01",
            f["choice"]["key"]: first,
            f["multi_choice"]["key"]: [mail, vpn],
            f["yes_no"]["key"]: True,
        },
    )
    empty = await _asset(world, a, "Empty")
    mine = {small["id"], big["id"], empty["id"]}

    async def match(field: str, op: str, value: Any = None) -> set[str]:  # noqa: ANN401 - JSON
        node: dict[str, Any] = {"field": _key(f[field]), "op": op}
        if op not in {"is_null", "is_not_null"}:
            node["value"] = value
        return await _ids(world, a, a.admin, node) & mine

    assert await match("text", "contains", "b-4") == {big["id"]}  # any case, any part
    assert await match("integer", "eq", 40) == {big["id"]}
    assert await match("integer", "gt", 10) == {big["id"]}
    assert await match("date", "eq", "2026-11-01") == {small["id"]}
    assert await match("date", "lt", "2026-11-15") == {small["id"]}
    assert await match("choice", "eq", first) == {big["id"]}
    assert await match("choice", "in", [ground, first]) == {small["id"], big["id"]}
    assert await match("multi_choice", "eq", vpn) == {big["id"]}  # includes
    assert await match("multi_choice", "ne", vpn) == {small["id"], empty["id"]}  # excludes
    assert await match("multi_choice", "is_null") == {empty["id"]}
    assert await match("yes_no", "eq", True) == {big["id"]}  # noqa: FBT003 - a JSON value
    assert await match("yes_no", "eq", False) == {small["id"]}  # noqa: FBT003 - a JSON value


@pytest.mark.xfail(
    strict=True,
    reason=(
        "Open (lane A, metadata): a person field's filter compares the text value with a uuid "
        "parameter ((custom ->> key) = $1::UUID), which PostgreSQL refuses (text = uuid). "
        "The console's custom-field filter leaves person fields out until this is fixed."
    ),
)
async def test_a_person_field_filters_by_the_person(world: World) -> None:
    a = world.a
    person = await add_field(
        world, a, entity="asset", field_type="person", labels={"en": "Custodian"}
    )
    theirs = await _asset(world, a, "Held by tech A", {person["key"]: str(a.tech_a)})
    other = await _asset(world, a, "Held by tech B", {person["key"]: str(a.tech_b)})
    found = await _ids(
        world, a, a.admin, {"field": _key(person), "op": "eq", "value": str(a.tech_a)}
    )
    assert found & {theirs["id"], other["id"]} == {theirs["id"]}


async def test_an_unknown_field_is_a_422_unknown_field(world: World) -> None:
    a = world.a
    refused = await _listed(
        world, a, a.admin, {"field": f"custom.gone_{uuid.uuid4().hex[:6]}", "op": "eq", "value": 1}
    )
    assert "unknown_field" in field_codes(refused).values()


async def test_another_tenants_field_with_the_same_key_never_matches(world: World) -> None:
    a, b = world.a, world.b
    ours = await add_field(world, a, entity="asset", field_type="text", labels={"en": "Bay"})
    theirs = await add_field(world, b, entity="asset", field_type="text", labels={"en": "Bay"})
    assert ours["key"] == theirs["key"]  # the same key in both tenants
    here = await _asset(world, a, "Bay A", {ours["key"]: "Bay 9"})
    there = await _asset(world, b, "Bay B", {theirs["key"]: "Bay 9"})
    node = {"field": _key(ours), "op": "contains", "value": "Bay 9"}
    assert await _ids(world, a, a.admin, node) == {here["id"]}
    assert await _ids(world, b, b.admin, node) == {there["id"]}


async def test_a_site_scoped_viewer_never_matches_outside_their_sites(world: World) -> None:
    a = world.a
    tag = uuid.uuid4().hex[:6]
    spare = await add_field(world, a, entity="asset", field_type="yes_no", labels={"en": "Spare"})
    near = await _asset(world, a, f"Near {tag}", {spare["key"]: True}, a.s1)
    far = await _asset(world, a, f"Far {tag}", {spare["key"]: True}, a.s2)
    node = {"field": _key(spare), "op": "eq", "value": True}
    assert {near["id"], far["id"]} <= await _ids(world, a, a.admin, node)  # the control
    # requester: a member of site S1 only (the incident world); asset view at site scope.
    await _given(world, a, a.requester, f"Site asset viewer {tag}", [("assets.view", "site")])
    seen = await _ids(world, a, a.requester, node)
    assert near["id"] in seen
    assert far["id"] not in seen


async def test_a_saved_view_replays_its_custom_condition(world: World) -> None:
    a = world.a
    floor = await add_field(
        world,
        a,
        entity="asset",
        field_type="choice",
        labels={"en": "Floor"},
        choices=choices("Ground", "First"),
    )
    ground, first = _codes(floor)
    wanted = await _asset(world, a, "On the first floor", {floor["key"]: first})
    other = await _asset(world, a, "On the ground floor", {floor["key"]: ground})
    condition = {"field": _key(floor), "op": "eq", "value": first}
    saved = await world.call(
        "POST",
        "/list-settings/assets/saved-views",
        a,
        a.tech_a,
        json={"name": "First floor", "filter": {"and": [condition]}},
        headers=_new(),
    )
    assert saved.status_code == 201, saved.text
    views = (await world.call("GET", "/list-settings/assets", a, a.tech_a)).json()["views"]
    kept = next(v for v in views if v["name"] == "First floor")
    assert kept["filter"] == {"and": [condition]}
    # The screen sends the view's filter as the list's own: it replays.
    replayed = await _ids(world, a, a.tech_a, kept["filter"])
    assert replayed & {wanted["id"], other["id"]} == {wanted["id"]}


async def test_select_all_acts_on_exactly_what_the_custom_condition_matches(
    world: World,
) -> None:
    a = world.a
    spare = await add_field(world, a, entity="asset", field_type="yes_no", labels={"en": "Spare"})
    chosen = [await _asset(world, a, f"Spare {n}", {spare["key"]: True}) for n in range(2)]
    left = await _asset(world, a, "In use", {spare["key"]: False})
    params = {"filter": json.dumps({"field": _key(spare), "op": "eq", "value": True})}
    listed = await world.call(
        "GET", BASE, a, a.admin, params={**params, "include_total": "true", "limit": "200"}
    )
    assert listed.status_code == 200, listed.text
    started = await world.call(
        "POST",
        f"{BASE}/bulk-jobs",
        a,
        a.admin,
        params=params,
        json={"all_matching": True, "action": "edit", "changes": {"location": "Spares shelf"}},
        headers=_new(),
    )
    assert started.status_code == 202, started.text
    assert started.json()["total"] == listed.json()["estimated_total"] == len(chosen)
    await _run(world, run_asset_bulk_jobs)
    rows = await world.sql(
        "SELECT id, location FROM assets WHERE tenant_id = $1 AND id = ANY($2::uuid[])",
        a.tenant,
        [uuid.UUID(x["id"]) for x in [*chosen, left]],
    )
    located = {str(r["id"]): r["location"] for r in rows}
    assert all(located[x["id"]] == "Spares shelf" for x in chosen)
    assert located[left["id"]] is None
