"""The approvals inbox's cards (Haider's portal pass, 12-15): the item and the approver's estimate.

Real PostgreSQL with RLS. A waiting approval carries the request's catalogue item (its names and
icon, the live item) and, by D-184, the approver's own request's estimate in the base currency
(D-164); a decided one carries the estimate as approved (D-189). Nobody else's request ever shows
in someone's inbox, so no sibling's money can.
"""

from typing import Any

import pytest

from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_approvals_api import approvals, decide
from tests.db.test_incidents_api import World
from tests.db.test_item_price_api import MODEL
from tests.db.test_service_requests_api import an_item, raise_request

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixtures, used by name

SR = "/service-requests"


async def _waiting_for_tech_a(world: World) -> tuple[dict[str, Any], dict[str, Any]]:
    a = world.a
    item = await an_item(
        world,
        a,
        names={"en": "Laptop for the cards", "ar": "حاسوب للبطاقات"},
        icon="laptop",
        questions=[MODEL],
        price="500.00",
        approval={"approvers": [{"kind": "person", "person_id": str(a.tech_a)}]},
    )
    made = await raise_request(
        world, a, a.requester, catalog_item_id=item["id"], answers={"model": "pro"}
    )
    assert made.status_code == 201, made.text
    return item, dict(made.json())


async def test_a_waiting_card_shows_the_item_and_my_own_estimate(world: World) -> None:
    a = world.a
    item, record = await _waiting_for_tech_a(world)
    inbox = await world.call("GET", f"{SR}/my-approvals", a, a.tech_a)
    assert inbox.status_code == 200, inbox.text
    [card] = [i for i in inbox.json()["items"] if i["record_id"] == record["id"]]
    assert card["item"] == {
        "names": {"en": "Laptop for the cards", "ar": "حاسوب للبطاقات"},
        "icon": "laptop",
    }
    # 500 + the "pro" option's 100, once (D-184), in the base currency (D-164).
    assert (card["estimate"], card["estimate_period"]) == ("600.00", "once")
    assert card["currency"]
    # Somebody who isn't its approver has no card for it at all, so never its money.
    other = await world.call("GET", f"{SR}/my-approvals", a, a.tech_b)
    assert record["id"] not in {i["record_id"] for i in other.json()["items"]}
    assert item["id"] == card["catalog_item_id"]


async def test_a_decided_card_shows_the_estimate_as_approved(world: World) -> None:
    a = world.a
    _, record = await _waiting_for_tech_a(world)
    [row] = await approvals(world, a, a.tech_a, record)
    done = await decide(world, a, a.tech_a, record, row, "approve")
    assert done.status_code == 200, done.text
    decided = await world.call("GET", f"{SR}/my-approvals/decided", a, a.tech_a)
    [card] = [i for i in decided.json()["items"] if i["record_id"] == record["id"]]
    assert card["state"] == "approved"
    assert (card["estimate"], card["estimate_period"]) == ("600.00", "once")  # D-189
    assert card["item"]["icon"] == "laptop"


async def test_a_request_without_a_price_has_no_money_on_its_card(world: World) -> None:
    a = world.a
    item = await an_item(
        world, a, approval={"approvers": [{"kind": "person", "person_id": str(a.tech_a)}]}
    )
    made = await raise_request(
        world, a, a.requester, catalog_item_id=item["id"], answers={"model": "air"}
    )
    assert made.status_code == 201, made.text
    inbox = await world.call("GET", f"{SR}/my-approvals", a, a.tech_a)
    [card] = [i for i in inbox.json()["items"] if i["record_id"] == made.json()["id"]]
    assert (card["estimate"], card["estimate_period"], card["currency"]) == (None, None, None)
    assert card["item"]["names"]["en"]
