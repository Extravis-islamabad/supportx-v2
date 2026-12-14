"""WP-047b S3 (REQ-CAT-029, 0249): an item's business service and the technical view.

Real PostgreSQL with RLS. An item may name the business service it belongs to: a CI of the
business service type (or below it) that the editor may see, checked through cmdb's public
interface. Lane B's cases: a CI of another type, a hidden one, an end-of-life one newly set
(refused) or already saved (kept) and another tenant's are each one refusal, never named. The
console's technical view lists technician-only items with their service and the service's CIs;
the portal (the business view) never shows a service or a CI.
"""

import uuid
from typing import Any

from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_catalog_api import add
from tests.db.test_cmdb_api import _ci, _eol_in_pickers, _states
from tests.db.test_incidents_api import CONSOLE, Org, World, problem, role
from tests.db.test_knowledge_api import _match

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world"]  # the fixtures, re-used


async def _service(world: World, org: Org, name: str, **extra: Any) -> str:  # noqa: ANN401
    made = await _ci(world, org, name, "business_service", **extra)
    assert made.status_code == 201, made.text
    return str(made.json()["id"])


async def _patch(world: World, org: Org, item: dict[str, Any], **body: Any) -> Any:  # noqa: ANN401
    current = (await world.call("GET", f"/catalog/items/{item['id']}", org, org.admin)).json()
    return await world.call(
        "PATCH",
        f"/catalog/items/{item['id']}",
        org,
        org.admin,
        json=body,
        headers={**_match(current["version"]), **CONSOLE},
    )


async def test_cat_029_a_business_service_is_saved_and_named_in_the_technical_view(
    world: World,
) -> None:
    a = world.a
    service = await _service(world, a, "Payroll S3")
    made = await add(
        world,
        a,
        a.admin,
        names={"en": "Reset S3"},
        audience="technicians",
        business_service_id=service,
    )
    assert made.status_code == 201, made.text
    item = made.json()
    assert item["business_service_id"] == service
    view = await world.call("GET", "/catalog/technical-view", a, a.admin)
    assert view.status_code == 200, view.text
    row = next(r for r in view.json() if r["item"]["id"] == item["id"])
    assert row["business_service"]["name"] == "Payroll S3"  # AC2
    assert row["item"]["audience"] == "technicians"  # AC1: technician-only items are listed
    cis = await world.call("GET", f"/catalog/business-services/{service}/cis", a, a.admin)
    assert cis.status_code == 200, cis.text


async def test_cat_029_the_portal_never_shows_the_service_or_the_technical_view(
    world: World,
) -> None:
    a = world.a
    service = await _service(world, a, "Mail S3")
    made = await add(world, a, a.admin, names={"en": "Mailbox S3"}, business_service_id=service)
    assert made.status_code == 201, made.text
    seen = await world.call("GET", f"/catalog/items/{made.json()['id']}", a, a.requester)
    assert seen.status_code == 200, seen.text
    assert seen.json()["business_service_id"] is None  # the business view: no CI ever
    assert (await world.call("GET", "/catalog/technical-view", a, a.requester)).status_code == 404
    cis = await world.call("GET", f"/catalog/business-services/{service}/cis", a, a.requester)
    assert cis.status_code == 404


async def test_lane_b_a_non_service_or_another_tenants_ci_is_refused_never_named(
    world: World,
) -> None:
    a, b = world.a, world.b
    server = await _ci(world, a, "Box S3")  # a server, not a business service
    theirs = await _service(world, b, "Their service S3")
    for ci in (server.json()["id"], theirs, str(uuid.uuid4())):
        refused = await add(world, a, a.admin, names={"en": "Bad S3"}, business_service_id=ci)
        assert refused.status_code == 422, (refused.status_code, refused.text)
        assert "not_a_business_service" in refused.text
        assert "Box S3" not in refused.text
        assert "Their service S3" not in refused.text


async def test_lane_b_a_hidden_service_is_refused_for_an_editor_who_cannot_see_it(
    world: World,
) -> None:
    a = world.a
    service = await _service(world, a, "Hidden S3")
    editor = await role(
        world, a, f"Catalogue S3 {uuid.uuid4().hex[:6]}", [("catalog_items.manage", "all")]
    )
    # Technicians see every CI by default; a catalogue editor with no CMDB right sees none.
    assigned = await world.call("PUT", f"/users/{a.requester2}/roles/{editor}", a, a.admin)
    assert assigned.status_code in {200, 204}, assigned.text
    refused = await add(
        world, a, a.requester2, names={"en": "Hidden ref S3"}, business_service_id=service
    )
    assert problem(refused)[0] == 422, refused.text
    assert "not_a_business_service" in refused.text
    assert "Hidden S3" not in refused.text


async def test_lane_b_end_of_life_is_refused_when_newly_set_and_kept_when_saved(
    world: World,
) -> None:
    a = world.a
    await _eol_in_pickers(world, a, left_out=True)
    states = await _states(world, a)
    service = await _service(world, a, "Old S3")
    made = await add(world, a, a.admin, names={"en": "Old ref S3"}, business_service_id=service)
    assert made.status_code == 201, made.text
    item = made.json()
    # The service goes end of life; the saved link stays valid through an unrelated edit.
    ci = (await world.call("GET", f"/cmdb/cis/{service}", a, a.admin)).json()
    retired = await world.call(
        "PATCH",
        f"/cmdb/cis/{service}",
        a,
        a.admin,
        json={"state_id": states["retired"]["id"]},
        headers={**_match(ci["version"]), **CONSOLE},
    )
    assert retired.status_code == 200, retired.text
    # A full-body save re-sends the unchanged service: still 200, one version, no service change
    # (lane B's #936 review: the ID is compared as an ID, not as the JSON string).
    before = (await world.call("GET", f"/catalog/items/{item['id']}", a, a.admin)).json()
    kept = await _patch(world, a, item, featured=True, business_service_id=service)
    assert kept.status_code == 200, kept.text
    assert kept.json()["version"] == before["version"] + 1
    assert kept.json()["business_service_id"] == service
    # Newly setting an end-of-life service is refused (the pickers' rule).
    other = await _service(world, a, "Old two S3", state_id=states["retired"]["id"])
    refused = await _patch(world, a, item, business_service_id=other)
    assert refused.status_code == 422, (refused.status_code, refused.text)
    assert "ci_not_linkable" in refused.text
