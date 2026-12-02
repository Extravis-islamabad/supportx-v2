"""Item form sections and rules (WP-047b S2a; REQ-CAT-011), real PostgreSQL with RLS.

The server enforces the item's rules on every path that takes answers: an answer to a question
in a hidden section is refused (`not_shown`, AC1), a question the rules require is required, an
answer a rule fills is stored; the same on a later change of answers. Requesters receive only
the rules over their own questions. Invalid sections and rules are refused on save. Essentials
(no licence feature needed).
"""

from typing import Any

from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_approvals_api import fresh
from tests.db.test_incidents_api import CONSOLE, Org, World, field_codes
from tests.db.test_service_requests_api import SR, an_item, raise_request

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world"]  # the fixture, re-used

DEVICE = {
    "key": "device",
    "label": {"en": "Device"},
    "kind": "choice",
    "required": True,
    "options": ["laptop", "desktop"],
}
RAM = {
    "key": "ram",
    "label": {"en": "Memory"},
    "kind": "text",
    "required": True,
    "section": "laptop_options",
}
FLOOR = {"key": "floor", "label": {"en": "Floor"}, "kind": "text"}
COST_CODE = {
    "key": "cost_code",
    "label": {"en": "Cost code"},
    "kind": "text",
    "shown_to": ["technician"],
}
SECTIONS = [{"key": "laptop_options", "label": {"en": "Laptop options"}}]
NOT_LAPTOP = {
    "id": "not_laptop",
    "when": {"field": "device", "op": "ne", "value": "laptop"},
    "then": [{"do": "hide", "field": "section.laptop_options"}],
}
DESKTOP_FLOOR = {
    "id": "desk_floor",
    "when": {"field": "device", "op": "eq", "value": "desktop"},
    "then": [{"do": "set", "field": "floor", "value": "3"}],
}
STAFF_RULE = {
    "id": "staff",
    "when": {"field": "cost_code", "op": "is_not_null"},
    "then": [{"do": "require", "field": "floor"}],
}


async def ruled_item(world: World, org: Org) -> dict[str, Any]:
    return await an_item(
        world,
        org,
        questions=[DEVICE, RAM, FLOOR, COST_CODE],
        form_sections=SECTIONS,
        form_rules=[NOT_LAPTOP, DESKTOP_FLOOR, STAFF_RULE],
    )


async def raised(world: World, org: Org, item: dict[str, Any], answers: dict[str, Any]) -> Any:  # noqa: ANN401 - httpx response
    return await raise_request(
        world,
        org,
        org.admin,
        catalog_item_id=item["id"],
        answers=answers,
        on_behalf_of_id=str(org.requester),
        group_id=str(org.ga),
    )


async def test_ac1_an_answer_in_a_hidden_section_is_refused(world: World) -> None:
    """AC1: "if the device is a laptop, show 'Laptop options'": the API refuses its answers."""
    a = world.a
    item = await ruled_item(world, a)
    refused = await raised(world, a, item, {"device": "desktop", "ram": "16 GB"})
    assert field_codes(refused) == {"answers.ram": "not_shown"}


async def test_a_shown_section_is_required_and_a_hidden_one_is_not(world: World) -> None:
    a = world.a
    item = await ruled_item(world, a)
    missing = await raised(world, a, item, {"device": "laptop"})
    assert field_codes(missing) == {"answers.ram": "required"}
    made = await raised(world, a, item, {"device": "laptop", "ram": "16 GB"})
    assert made.status_code == 201, made.text
    hidden = await raised(world, a, item, {"device": "desktop"})
    assert hidden.status_code == 201, hidden.text


async def test_a_rule_fills_an_empty_answer_and_it_is_stored(world: World) -> None:
    a = world.a
    item = await ruled_item(world, a)
    made = await raised(world, a, item, {"device": "desktop"})
    assert made.status_code == 201, made.text
    assert (await fresh(world, a, made.json()))["answers"] == {"device": "desktop", "floor": "3"}
    typed = await raised(world, a, item, {"device": "desktop", "floor": "5"})
    assert (await fresh(world, a, typed.json()))["answers"]["floor"] == "5"  # never overwritten


async def test_changed_answers_follow_the_rules_too(world: World) -> None:
    """The same check on a later change (WP-047a S3b's answers route)."""
    a = world.a
    item = await ruled_item(world, a)
    made = await raised(world, a, item, {"device": "laptop", "ram": "8 GB"})
    assert made.status_code == 201, made.text
    current = await fresh(world, a, made.json())
    changed = await world.call(
        "PATCH",
        f"{SR}/{current['id']}/answers",
        a,
        a.admin,
        json={"answers": {"device": "desktop"}},
        headers={"If-Match": f'"{current["version"]}"', **CONSOLE},
    )
    # The kept "ram" answer now sits in a hidden section: refused, labelled, nothing saved.
    assert field_codes(changed) == {"answers.ram": "not_shown"}
    after = await fresh(world, a, made.json())
    assert after["answers"]["device"] == "laptop"


async def test_requesters_get_only_the_rules_over_their_own_questions(world: World) -> None:
    a = world.a
    item = await ruled_item(world, a)
    staff = await world.call("GET", f"/catalog/items/{item['id']}", a, a.admin)
    assert {r["id"] for r in staff.json()["form_rules"]} == {"not_laptop", "desk_floor", "staff"}
    seen = await world.call("GET", f"/catalog/items/{item['id']}", a, a.requester)
    assert seen.status_code == 200, seen.text
    body = seen.json()
    assert {r["id"] for r in body["form_rules"]} == {"not_laptop", "desk_floor"}
    assert "cost_code" not in str(body)  # never a staff question's key
    assert body["form_sections"][0]["key"] == "laptop_options"
    assert next(q for q in body["questions"] if q["key"] == "ram")["section"] == "laptop_options"


async def test_invalid_sections_and_rules_are_refused_on_save(world: World) -> None:
    a = world.a
    bad = await world.call(
        "POST",
        "/catalog/items",
        a,
        a.admin,
        json={
            "names": {"en": "Bad form"},
            "questions": [DEVICE, {**RAM, "section": "nowhere"}],
            "form_sections": SECTIONS,
            "form_rules": [
                {
                    "id": "x",
                    "when": {"field": "device", "op": "eq", "value": "laptop"},
                    "then": [
                        {"do": "require", "field": "section.laptop_options"},
                        {"do": "hide", "field": "ghost"},
                    ],
                }
            ],
        },
        headers={"Idempotency-Key": "s2a-bad-form", **CONSOLE},
    )
    assert field_codes(bad) == {
        "questions.1.section": "unknown_section",
        "form_rules.0.then.0.do": "invalid_choice",
        "form_rules.0.then.1.field": "not_a_form_field",
    }


async def test_an_item_without_rules_is_unchanged(world: World) -> None:
    """An item saved before S2a: no sections, no rules, the same answers check as before."""
    a = world.a
    item = await an_item(world, a)
    assert item["form_sections"] == []
    assert item["form_rules"] == []
    missing = await raised(world, a, item, {})
    assert field_codes(missing) == {"answers.model": "required"}
