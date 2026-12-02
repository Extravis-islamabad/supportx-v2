"""Lookup questions on item forms (WP-047b S2c; REQ-CAT-009), real PostgreSQL with RLS.

AC1: an asset question scoped to "mine" takes only the requested-for person's own assets.
AC2: the server refuses any record the person filling the form may not see (`not_visible`),
whatever the browser offered; the coordinator's condition 1: naming someone else as the person
it is for never lets a requester reach that person's assets. AC3: the chosen asset is linked to
the request, in the same transaction.
"""

from typing import Any

import pytest

from tests.db import test_incidents_api
from tests.db.test_approvals_api import manager_of
from tests.db.test_asset_audits_api import _asset, _hold
from tests.db.test_cmdb_api import _ci, _states
from tests.db.test_incidents_api import Org, World, field_codes
from tests.db.test_service_requests_api import SR, an_item, raise_request

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

ASSET_Q = {
    "key": "laptop",
    "label": {"en": "Which of your laptops?"},
    "kind": "asset",
    "scope": "mine",
    "required": True,
}
SITE_Q = {"key": "where", "label": {"en": "Site"}, "kind": "site"}
CI_Q = {"key": "system", "label": {"en": "Which system?"}, "kind": "ci"}


async def _raise(world: World, org: Org, item: dict[str, Any], by: Any, **body: Any) -> Any:  # noqa: ANN401 - httpx and JSON
    return await raise_request(world, org, by, catalog_item_id=item["id"], **body)


async def test_ac1_ac3_my_asset_is_taken_and_linked_and_anothers_is_refused(world: World) -> None:
    a = world.a
    item = await an_item(world, a, questions=[ASSET_Q])
    mine = await _asset(world, a, "Sara's laptop")
    await _hold(world, a, mine, a.requester)
    theirs = await _asset(world, a, "Omar's laptop")
    await _hold(world, a, theirs, a.requester2)
    refused = await _raise(
        world, a, item, a.admin,
        answers={"laptop": theirs["id"]}, on_behalf_of_id=str(a.requester), group_id=str(a.ga),
    )  # fmt: skip
    assert field_codes(refused) == {"answers.laptop": "not_visible"}
    made = await _raise(
        world, a, item, a.admin,
        answers={"laptop": mine["id"]}, on_behalf_of_id=str(a.requester), group_id=str(a.ga),
    )  # fmt: skip
    assert made.status_code == 201, made.text
    linked = await world.call("GET", f"{SR}/{made.json()['id']}/assets", a, a.admin)
    assert linked.status_code == 200, linked.text
    assert [x["asset_id"] for x in linked.json()["items"]] == [mine["id"]]


async def test_condition_1_a_requester_never_reaches_a_colleagues_asset(world: World) -> None:
    """Naming a colleague's asset as their own: refused, labelled, saying nothing more."""
    a = world.a
    item = await an_item(world, a, questions=[ASSET_Q])
    theirs = await _asset(world, a, "Colleague's laptop")
    await _hold(world, a, theirs, a.requester2)
    refused = await _raise(world, a, item, a.requester, answers={"laptop": theirs["id"]})
    assert field_codes(refused) == {"answers.laptop": "not_visible"}
    unknown = await _raise(
        world, a, item, a.requester, answers={"laptop": "01900000-0000-7000-8000-000000000999"}
    )
    assert field_codes(unknown) == {"answers.laptop": "not_visible"}  # the same answer


async def test_a_site_must_exist_and_lookup_shapes_are_checked(world: World) -> None:
    a = world.a
    item = await an_item(world, a, questions=[SITE_Q])
    ghost = await _raise(
        world, a, item, a.admin,
        answers={"where": "01900000-0000-7000-8000-000000000998"},
        on_behalf_of_id=str(a.requester), group_id=str(a.ga),
    )  # fmt: skip
    assert field_codes(ghost) == {"answers.where": "not_visible"}
    shape = await _raise(
        world, a, item, a.admin,
        answers={"where": ["a", "b"]}, on_behalf_of_id=str(a.requester), group_id=str(a.ga),
    )  # fmt: skip
    assert field_codes(shape) == {"answers.where": "invalid_value"}


async def test_an_asset_question_needs_its_scope(world: World) -> None:
    a = world.a
    no_scope = {k: v for k, v in ASSET_Q.items() if k != "scope"}
    bad = await world.call(
        "POST",
        "/catalog/items",
        a,
        a.admin,
        json={"names": {"en": "No scope"}, "questions": [no_scope, {**SITE_Q, "scope": "mine"}]},
        headers={"Idempotency-Key": "s2c-no-scope", **test_incidents_api.CONSOLE},
    )
    assert field_codes(bad) == {
        "questions.0.scope": "required",
        "questions.1.scope": "not_allowed",
    }


async def test_condition_1_naming_a_colleague_falls_back_to_my_own_assets(world: World) -> None:
    """The submitter may not see the colleague's assets: "mine" offers the submitter's own."""
    a = world.a
    item = await an_item(world, a, questions=[ASSET_Q])
    own = await _asset(world, a, "My own laptop")
    await _hold(world, a, own, a.requester)
    theirs = await _asset(world, a, "The colleague's laptop")
    await _hold(world, a, theirs, a.requester2)
    await manager_of(world, a.requester2, a.requester)  # may raise for their report
    body = {"on_behalf_of_id": str(a.requester2)}
    refused = await _raise(world, a, item, a.requester, answers={"laptop": theirs["id"]}, **body)
    assert field_codes(refused) == {"answers.laptop": "not_visible"}
    made = await _raise(world, a, item, a.requester, answers={"laptop": own["id"]}, **body)
    assert made.status_code == 201, made.text


async def test_an_end_of_life_ci_is_refused_on_its_answer(world: World) -> None:
    """Lane B's #659 review: CI lookups follow `can_link` (end-of-life CIs left out of pickers,
    the tenant's default), so the answer is refused, never the link after it."""
    a = world.a
    item = await an_item(world, a, questions=[CI_Q])
    states = await _states(world, a)
    live = (await _ci(world, a, "Lookup live box")).json()
    old = (await _ci(world, a, "Lookup old box", state_id=states["retired"]["id"])).json()
    body = {"on_behalf_of_id": str(a.requester), "group_id": str(a.ga)}
    refused = await _raise(world, a, item, a.admin, answers={"system": old["id"]}, **body)
    assert field_codes(refused) == {"answers.system": "not_visible"}
    made = await _raise(world, a, item, a.admin, answers={"system": live["id"]}, **body)
    assert made.status_code == 201, made.text
    linked = await world.call("GET", f"{SR}/{made.json()['id']}/cis", a, a.admin)
    assert linked.status_code == 200, linked.text
    assert [x["ci_id"] for x in linked.json()["items"]] == [live["id"]]


async def test_two_questions_naming_one_asset_link_it_once(world: World) -> None:
    a = world.a
    second = {**ASSET_Q, "key": "spare", "required": False}
    item = await an_item(world, a, questions=[ASSET_Q, second])
    mine = await _asset(world, a, "The one laptop")
    await _hold(world, a, mine, a.requester)
    made = await _raise(
        world, a, item, a.admin,
        answers={"laptop": mine["id"], "spare": mine["id"]},
        on_behalf_of_id=str(a.requester), group_id=str(a.ga),
    )  # fmt: skip
    assert made.status_code == 201, made.text
    linked = await world.call("GET", f"{SR}/{made.json()['id']}/assets", a, a.admin)
    assert [x["asset_id"] for x in linked.json()["items"]] == [mine["id"]]


async def test_record_pages_name_only_what_the_reader_may_see(world: World) -> None:
    """Lane C's #659 review and the coordinator's condition: a chosen record is named only for a
    reader who may see it; anyone else gets null ("a record you can't view"), never its name."""
    a = world.a
    many = {**ASSET_Q, "key": "kit", "scope": "visible", "multiple": True}
    item = await an_item(world, a, questions=[many])
    own = await _asset(world, a, "Requester's own laptop")
    await _hold(world, a, own, a.requester)
    other = await _asset(world, a, "Someone else's monitor")
    await _hold(world, a, other, a.requester2)
    made = await _raise(
        world, a, item, a.admin,
        answers={"kit": [own["id"], other["id"]]},
        on_behalf_of_id=str(a.requester), group_id=str(a.ga),
    )  # fmt: skip
    assert made.status_code == 201, made.text
    record = made.json()["id"]
    staff = await world.call("GET", f"{SR}/{record}/answer-names", a, a.admin)
    assert staff.status_code == 200, staff.text
    assert "Requester's own laptop" in (staff.json()["names"][own["id"]] or "")
    assert "Someone else's monitor" in (staff.json()["names"][other["id"]] or "")
    portal = await world.call(
        "GET",
        f"/portal/service-requests/{record}/answer-names",
        a,
        a.requester,
        headers={"X-SupportX-Client": "portal"},
    )
    assert portal.status_code == 200, portal.text
    names = portal.json()["names"]
    assert "Requester's own laptop" in (names[own["id"]] or "")
    assert names[other["id"]] is None
    assert "monitor" not in portal.text


async def test_the_portal_never_names_a_staff_only_lookup(world: World) -> None:
    """Lane C's #659 review: a technician-only lookup is left out of the portal's names (as the
    portal's record read leaves its answer out); the staff route still names it."""
    a = world.a
    staff_q = {
        **ASSET_Q,
        "key": "spare_unit",
        "scope": "visible",
        "required": False,
        "shown_to": ["technician"],
    }
    item = await an_item(world, a, questions=[staff_q])
    spare = await _asset(world, a, "Spare unit in stores")
    made = await _raise(
        world, a, item, a.admin,
        on_behalf_of_id=str(a.requester), group_id=str(a.ga),
    )  # fmt: skip
    assert made.status_code == 201, made.text
    record = made.json()["id"]
    await world.sql(
        "UPDATE work_items SET answers = jsonb_build_object('spare_unit', $3::text)"
        " WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        made.json()["id"],
        spare["id"],
    )
    staff = await world.call("GET", f"{SR}/{record}/answer-names", a, a.admin)
    assert "Spare unit in stores" in (staff.json()["names"][spare["id"]] or "")
    portal = await world.call(
        "GET",
        f"/portal/service-requests/{record}/answer-names",
        a,
        a.requester,
        headers={"X-SupportX-Client": "portal"},
    )
    assert portal.status_code == 200, portal.text
    assert portal.json()["names"] == {}
    assert spare["id"] not in portal.text
