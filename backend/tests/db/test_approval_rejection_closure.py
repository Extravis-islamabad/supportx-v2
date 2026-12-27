"""An approval rejection that closes a record closes it with "approval_rejected" (seed v8).

Found while building 0243 (lane A, 2026-12-11): with the default closure rules (a closure code
required to close), a change's acceptance rejection was refused (422 `closure_rules`): the move
into the closed `submission_rejected` asked for a code no decision can give, so a change could not
be rejected at all. A request's rejection closed it with no code. Now both close with the system
code "approval_rejected" (the coordinator's ruling): never offered when closing, refused when a
person sends it (422 `system_only`), shown on the record and in history. Every closed record still
says why it closed. Not "rejected": that is a release's own code, which people choose.

Releases' approval rejections land in open statuses (their plan or acceptance goes back), and an
incident's approval never moves its status, so neither type gets the code. Merge and convert keep
no code: their status says why (PROGRESS).
"""

import uuid
from typing import Any

from tests.db.test_changes_api import CHG, a_change, move
from tests.db.test_incidents_api import CONSOLE, Org, World, world
from tests.db.test_service_requests_api import SR, an_item, raise_request

__all__ = ["world"]  # the fixture, re-used

AWAITING = "submission_awaiting_acceptance"
CODE = "approval_rejected"


async def _closure_codes(world: World, org: Org, path: str) -> list[str]:
    shown = await world.call("GET", f"{path}/settings", org, org.admin)
    assert shown.status_code == 200, shown.text
    return [c["code"] for c in shown.json()["closure_codes"]]


async def _change_waiting_on(world: World, org: Org, approver: uuid.UUID) -> dict[str, Any]:
    current = (await world.call("GET", f"{CHG}/settings", org, org.admin)).json()
    assert "closure_code" in current["closure"]["close_requires"]  # the default rules
    saved = await world.call(
        "PUT",
        f"{CHG}/settings/stages/submission/approvals",
        org,
        org.admin,
        json={
            "approvals": {
                "raised_by": AWAITING,
                "approved": "submission_accepted",
                "rejected": "submission_rejected",
                "levels": [{"rule": "any", "approvers": [{"user_id": str(approver)}]}],
            }
        },
        headers={"If-Match": f'"{current["version"]}"', **CONSOLE},
    )
    assert saved.status_code == 200, saved.text
    item = await a_change(world, org)
    assert (await move(world, org, item, AWAITING)).status_code == 200
    return item


async def test_a_change_rejected_at_acceptance_closes_with_approval_rejected(
    world: World,
) -> None:
    a = world.a
    item = await _change_waiting_on(world, a, a.tech_a)
    rows = (await world.call("GET", f"{CHG}/{item['id']}/approvals", a, a.admin)).json()["items"]
    [row] = [r for r in rows if r["approver_id"] == str(a.tech_a)]
    rejected = await world.call(
        "POST",
        f"{CHG}/{item['id']}/approvals/{row['id']}/decision",
        a,
        a.tech_a,
        json={"decision": "reject", "comment": "Not this quarter"},
        headers={"If-Match": f'"{row["version"]}"', **CONSOLE},
    )
    assert rejected.status_code == 200, rejected.text  # was 422 closure_rules
    after = (await world.call("GET", f"{CHG}/{item['id']}", a, a.admin)).json()
    assert (after["status"], after["closure_code"]) == ("submission_rejected", CODE)
    history = await world.sql(
        "SELECT 1 FROM field_changes WHERE tenant_id = $1 AND record_id = $2::uuid "
        "AND field = 'closure_code' AND new_value = to_jsonb($3::text)",
        a.tenant,
        item["id"],
        CODE,
    )
    assert history, "the closure code is in the record's history"


async def test_a_rejected_request_closes_with_approval_rejected(world: World) -> None:
    a = world.a
    await world.sql("UPDATE users SET manager_id = $1 WHERE id = $2", a.tech_a, a.requester)
    made_item = await an_item(world, a, approval={"approvers": [{"kind": "requested_for_manager"}]})
    made = await raise_request(
        world, a, a.requester, catalog_item_id=made_item["id"], answers={"model": "air"}
    )
    assert made.status_code == 201, made.text
    record = made.json()
    [entry] = (await world.call("GET", f"{SR}/{record['id']}/approvals", a, a.tech_a)).json()[
        "items"
    ]
    rejected = await world.call(
        "POST",
        f"{SR}/{record['id']}/approvals/{entry['id']}/decision",
        a,
        a.tech_a,
        json={"decision": "reject", "comment": "Not in budget"},
        headers={"If-Match": f'"{entry["version"]}"', **CONSOLE},
    )
    assert rejected.status_code == 200, rejected.text
    after = (await world.call("GET", f"{SR}/{record['id']}", a, a.admin)).json()
    assert (after["status"], after["closure_code"]) == ("rejected", CODE)


async def test_nobody_chooses_approval_rejected(world: World) -> None:
    """The system's code: a person who sends it is refused, whatever the type."""
    a = world.a
    item = await world.create(a, a.admin)
    refused = await world.act(
        a, a.admin, item, "resolve", resolution="<p>Done</p>", closure_code=CODE
    )
    assert refused.status_code == 422, refused.text
    assert {e["code"] for e in refused.json()["errors"]} == {"system_only"}


async def test_only_the_types_a_rejection_closes_are_seeded_with_it(world: World) -> None:
    a = world.a
    assert CODE in await _closure_codes(world, a, CHG)
    assert CODE in await _closure_codes(world, a, SR)
    assert CODE not in await _closure_codes(world, a, "/incidents")
    assert CODE not in await _closure_codes(world, a, "/releases")
    assert "rejected" in await _closure_codes(world, a, "/releases")  # a release's own, chosen
