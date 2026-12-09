"""REQ-CHG-015: a change's custom fields per stage. Real PostgreSQL.

The normal change template (seeded) gets two custom fields with stage rules:

- AC1: "rollback window" is required to leave planning. Planning is left by the plan's
  approval, decided by an approver who cannot fill it, so it is asked for when the plan is sent
  for approval, and the move is refused while it is empty.
- AC2: "vendor ticket" is read-only from implementation on ("after CAB review"). The record
  lists it in `read_only_fields` (the UI disables it) and the server refuses a PATCH regardless.
"""

import uuid
from typing import Any

import httpx
import pytest

from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_changes_api import CHG, _approve_pending, move, new_change
from tests.db.test_incidents_api import CONSOLE, Org, World

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixture, re-used


def _codes(response: httpx.Response) -> set[tuple[str, str]]:
    return {(e["field"].removeprefix("body."), e["code"]) for e in response.json()["errors"]}


async def _field(world: World, org: Org, name: str) -> str:
    made = await world.call(
        "POST",
        "/custom-fields",
        org,
        org.admin,
        json={"entity": "change", "field_type": "text", "labels": {"en": name}},
    )
    assert made.status_code == 201, made.text
    return str(made.json()["key"])


async def _rules(world: World, org: Org, rules: dict[str, Any]) -> dict[str, Any]:
    """The normal template's stage rules, set by the admin (If-Match)."""
    listed = (await world.call("GET", f"{CHG}/templates", org, org.admin)).json()
    normal = next(t for t in listed if t["code"] == "normal")
    saved = await world.call(
        "PATCH",
        f"{CHG}/templates/{normal['id']}",
        org,
        org.admin,
        json={"stage_rules": rules},
        headers={"If-Match": f'"{normal["version"]}"', **CONSOLE},
    )
    assert saved.status_code == 200, saved.text
    return dict(normal)


async def _fresh(world: World, org: Org, item: dict[str, Any]) -> dict[str, Any]:
    return dict((await world.call("GET", f"{CHG}/{item['id']}", org, org.admin)).json())


async def _planning(world: World, org: Org, template_id: str) -> dict[str, Any]:
    made = await new_change(world, org, org.admin, template_id=template_id)
    assert made.status_code == 201, made.text
    item = (await move(world, org, made.json(), "submission_awaiting_acceptance")).json()
    item = await _approve_pending(world, org, item)
    assert item["status"] == "planning_planning"
    wrote = await world.call(
        "PUT",
        f"{CHG}/{item['id']}/plan/backout",
        org,
        org.admin,
        json={"content": "<p>Restore the saved configuration</p>"},
        headers={"If-Match": '"0"', **CONSOLE},
    )
    assert wrote.status_code == 200, wrote.text
    return await _fresh(world, org, item)


async def _patch(world: World, org: Org, item: dict[str, Any], custom: dict[str, Any]) -> Any:  # noqa: ANN401 - httpx response
    return await world.call(
        "PATCH",
        f"{CHG}/{item['id']}",
        org,
        org.admin,
        json={"custom": custom, "confirm_lose_access": False},
        headers={"If-Match": f'"{item["version"]}"', **CONSOLE},
    )


async def test_req_chg_015_ac1_required_in_planning_is_asked_when_sent_for_approval(
    world: World,
) -> None:
    a = world.a
    window = await _field(world, a, f"Rollback window {uuid.uuid4().hex[:4]}")
    normal = await _rules(world, a, {"planning": {f"custom.{window}": {"required": True}}})
    item = await _planning(world, a, normal["id"])
    refused = await move(world, a, item, "planning_awaiting_approval")
    assert refused.status_code == 422, refused.text
    assert (f"custom.{window}", "required_to_leave_stage") in _codes(refused)
    filled = await _patch(world, a, item, {window: "Sat 22:00-02:00"})
    assert filled.status_code == 200, filled.text
    sent = await move(world, a, filled.json(), "planning_awaiting_approval")
    assert sent.status_code == 200, sent.text
    # The approver's decision then leaves planning as before.
    approved = await _approve_pending(world, a, sent.json())
    assert approved["stage"] == "cab_review"


async def test_req_chg_015_ac2_read_only_from_implementation_on(world: World) -> None:
    a = world.a
    vendor = await _field(world, a, f"Vendor ticket {uuid.uuid4().hex[:4]}")
    normal = await _rules(
        world, a, {"implementation": {f"custom.{vendor}": {"read_only_from": True}}}
    )
    item = await _planning(world, a, normal["id"])
    # Before implementation it may be changed, and is not listed read-only.
    assert f"custom.{vendor}" not in item["read_only_fields"]
    early = await _patch(world, a, item, {vendor: "VEN-1"})
    assert early.status_code == 200, early.text
    item = (await move(world, a, early.json(), "planning_awaiting_approval")).json()
    item = await _approve_pending(world, a, item)  # the plan: on to the CAB
    item = await _approve_pending(world, a, item)  # the CAB: on to implementation
    assert item["stage"] == "implementation"
    for stage_item in (item, (await move(world, a, item, "implementation_in_progress")).json()):
        fresh = await _fresh(world, a, stage_item)
        assert f"custom.{vendor}" in fresh["read_only_fields"]  # the UI disables it
        refused = await _patch(world, a, fresh, {vendor: "VEN-2"})  # the server refuses anyway
        assert refused.status_code == 422, refused.text
        assert (f"custom.{vendor}", "read_only_in_stage") in _codes(refused)
    # A later stage: the implementation done, the change moves on; still refused there.
    started = await _fresh(world, a, item)
    shown = (await world.call("GET", f"{CHG}/{item['id']}/schedule", a, a.admin)).json()
    row = next(r for r in shown if r["stage"] == "implementation")
    outcome = await world.call(
        "PATCH",
        f"{CHG}/{item['id']}/schedule/implementation",
        a,
        a.admin,
        json={"outcome": "successful"},
        headers={"If-Match": f'"{row["version"]}"', **CONSOLE},
    )
    assert outcome.status_code == 200, outcome.text
    done = await move(world, a, await _fresh(world, a, started), "implementation_implemented")
    assert done.status_code == 200, done.text
    later = await _fresh(world, a, item)
    assert later["stage"] not in {"planning", "cab_review", "implementation"}
    assert f"custom.{vendor}" in later["read_only_fields"]
    refused = await _patch(world, a, later, {vendor: "VEN-3"})
    assert refused.status_code == 422, refused.text
    assert (f"custom.{vendor}", "read_only_in_stage") in _codes(refused)
    assert (
        refused.json()["code"] == "validation_failed"
    )  # labelled: errors.field.read_only_in_stage
    assert (await _fresh(world, a, item))["custom"][vendor] == "VEN-1"
