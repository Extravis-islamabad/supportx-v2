"""Approvals at each stage of a release (WP-058a s5; REQ-REL-031) over HTTP.

Real PostgreSQL with RLS, on the work-item approval engine (WP-030):
- planning is approved in the app with no mail, and the release moves on to build (AC1);
- a second level opens only after the first is approved (AC3);
- majority rejects on an exact split (the tie case);
- the requester may not approve their own release (AC4);
- a named approver decides by being named, with no releases.approve, and only their own row;
- a role nobody holds goes to the approval administrators with the reason shown;
- canceling the release closes its open approvals.
"""

import uuid
from typing import Any

import httpx

from conftest import assign_system_role
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import CONSOLE, Org, World, role
from tests.db.test_release_parts_api import put_role, settings_version
from tests.db.test_releases_api import REL, a_release, moved, new_release

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world"]  # the fixture, re-used

APPROVER = [("releases.view", "all"), ("releases.approve", "all")]


async def approvers(world: World, org: Org, *people: uuid.UUID) -> None:
    """People who may approve releases."""
    granted = await role(world, org, f"Release approvers {uuid.uuid4().hex[:6]}", APPROVER)
    for person in people:
        assigned = await world.call("PUT", f"/users/{person}/roles/{granted}", org, org.admin)
        assert assigned.status_code == 204, assigned.text


async def planning_levels(
    world: World, org: Org, levels: list[dict[str, Any]], *, self_approval: bool = False
) -> None:
    response = await world.call(
        "PUT",
        f"{REL}/settings/stages/planning/approvals",
        org,
        org.admin,
        json={
            "approvals": {
                "raised_by": "planning_waiting_approval",
                "approved": "planning_plan_approved",
                "rejected": "planning_plan_rejected",
                "self_approval": self_approval,
                "levels": levels,
            }
        },
        headers={"If-Match": f'"{await settings_version(world, org)}"', **CONSOLE},
    )
    assert response.status_code == 200, response.text


async def to_waiting(world: World, org: Org, item: dict[str, Any]) -> dict[str, Any]:
    """Accepted, then sent for approval: the planning approvals open."""
    planning = await moved(world, org, item, "submission_accepted")
    return await moved(world, org, planning, "planning_waiting_approval")


async def approvals(world: World, org: Org, item: dict[str, Any]) -> list[dict[str, Any]]:
    response = await world.call("GET", f"{REL}/{item['id']}/approvals", org, org.admin)
    assert response.status_code == 200, response.text
    body = response.json()
    return list(body["items"] if isinstance(body, dict) else body)


async def decide(
    world: World,
    org: Org,
    item: dict[str, Any],
    row: dict[str, Any],
    user: uuid.UUID,
    decision: str = "approve",
) -> httpx.Response:
    body: dict[str, Any] = {"decision": decision}
    if decision == "reject":
        body["comment"] = "Not ready"
    return await world.call(
        "POST",
        f"{REL}/{item['id']}/approvals/{row['id']}/decision",
        org,
        user,
        json=body,
        headers={"If-Match": f'"{row["version"]}"', **CONSOLE},
    )


async def current(world: World, org: Org, item: dict[str, Any]) -> dict[str, Any]:
    return dict((await world.call("GET", f"{REL}/{item['id']}", org, org.admin)).json())


async def test_ac1_planning_approved_in_the_app_moves_the_release_on(world: World) -> None:
    a = world.a
    await approvers(world, a, a.tech_a)
    item = await a_release(world, a)
    held = await put_role(world, a, item, "release_manager", users=[a.tech_a])
    waiting = await to_waiting(world, a, {**item, "version": held.json()["version"]})
    assert waiting["status"] == "planning_waiting_approval"
    rows = await approvals(world, a, waiting)
    assert [(r["record_stage"], r["stage"], r["approver_id"]) for r in rows] == [
        ("planning", 1, str(a.tech_a))
    ]
    done = await decide(world, a, waiting, rows[0], a.tech_a)
    assert done.status_code == 200, done.text
    assert (await current(world, a, item))["status"] == "build_in_progress"  # no mail needed


async def test_ac3_level_two_opens_only_after_level_one(world: World) -> None:
    a = world.a
    await approvers(world, a, a.tech_a, a.tech_b)
    await planning_levels(
        world,
        a,
        [
            {"rule": "any", "approvers": [{"user_id": str(a.tech_a)}]},
            {"rule": "any", "approvers": [{"user_id": str(a.tech_b)}]},
        ],
    )
    waiting = await to_waiting(world, a, await a_release(world, a))
    first = await approvals(world, a, waiting)
    assert [r["stage"] for r in first] == [1]  # level 2 not yet
    assert (await decide(world, a, waiting, first[0], a.tech_a)).status_code == 200
    rows = await approvals(world, a, waiting)
    second = [r for r in rows if r["stage"] == 2]
    assert [r["approver_id"] for r in second] == [str(a.tech_b)]
    assert (await current(world, a, waiting))["status"] == "planning_waiting_approval"
    assert (await decide(world, a, waiting, second[0], a.tech_b)).status_code == 200
    assert (await current(world, a, waiting))["status"] == "build_in_progress"


async def test_majority_rejects_on_an_exact_split(world: World) -> None:
    a = world.a
    four = [a.tech_a, a.tech_b, a.tech_c, a.lead]
    await approvers(world, a, *four)
    await planning_levels(
        world, a, [{"rule": "majority", "approvers": [{"user_id": str(p)} for p in four]}]
    )
    waiting = await to_waiting(world, a, await a_release(world, a))
    rows = {r["approver_id"]: r for r in await approvals(world, a, waiting)}
    for person, decision in zip(four, ["approve", "approve", "reject", "reject"], strict=True):
        response = await decide(world, a, waiting, rows[str(person)], person, decision)
        assert response.status_code == 200, response.text
        if person == a.tech_c:  # 2 approve, 1 rejects: a majority (3 of 4) is still possible
            assert (await current(world, a, waiting))["status"] == "planning_waiting_approval"
    assert (await current(world, a, waiting))["status"] == "planning_plan_rejected"


async def test_ac4_the_requester_may_not_approve_their_own_release(world: World) -> None:
    a = world.a
    await approvers(world, a, a.tech_a)
    await planning_levels(world, a, [{"rule": "any", "approvers": [{"user_id": str(a.tech_a)}]}])
    made = await new_release(world, a, a.admin, requester_id=str(a.tech_a))
    assert made.status_code == 201, made.text
    waiting = await to_waiting(world, a, made.json())
    rows = await approvals(world, a, waiting)
    # The requester is the only approver: the administrators get it, and the reason is shown.
    assert [(r["approver_id"], r["route_reason"]) for r in rows] == [
        (None, "self_approval_blocked")
    ]


async def test_d153_a_release_manager_never_signs_off_their_own_release(world: World) -> None:
    """D-153 (lane B's review): the built-in release manager holds releases.approve at "all",
    so the segregation rule must also stop them on the row routed away from them."""
    a = world.a
    await assign_system_role(world.db.admin_url, a.tenant, a.tech_a, "release_manager")
    await planning_levels(world, a, [{"rule": "any", "approvers": [{"user_id": str(a.tech_a)}]}])
    made = await new_release(world, a, a.admin, requester_id=str(a.tech_a))
    assert made.status_code == 201, made.text
    waiting = await to_waiting(world, a, made.json())
    rows = await approvals(world, a, waiting)
    assert [(r["approver_id"], r["route_reason"]) for r in rows] == [
        (None, "self_approval_blocked")
    ]
    # They hold releases.approve now, but this release is theirs: refused, and nothing moves.
    own = await decide(world, a, waiting, rows[0], a.tech_a)
    assert own.status_code == 403, own.text
    assert (await current(world, a, waiting))["status"] == "planning_waiting_approval"
    # Another release manager may decide it.
    await assign_system_role(world.db.admin_url, a.tenant, a.tech_b, "release_manager")
    assert (await decide(world, a, waiting, rows[0], a.tech_b)).status_code == 200


async def test_a_named_approver_decides_by_being_named_and_only_their_own(world: World) -> None:
    """Named approvers need no releases.approve (as WP-030); it is for approvals one is not
    named on (the coordinator's and lane B's rule)."""
    a = world.a
    viewer = await role(world, a, "Release viewer", [("releases.view", "all")])
    for person in (a.tech_a, a.tech_b):
        await world.call("PUT", f"/users/{person}/roles/{viewer}", a, a.admin)
    await planning_levels(
        world,
        a,
        [
            {
                "rule": "all",
                "approvers": [{"user_id": str(a.tech_a)}, {"user_id": str(a.tech_b)}],
            }
        ],
    )
    waiting = await to_waiting(world, a, await a_release(world, a))
    rows = {r["approver_id"]: r for r in await approvals(world, a, waiting)}
    assert set(rows) == {str(a.tech_a), str(a.tech_b)}  # named, not routed away
    someone_elses = await decide(world, a, waiting, rows[str(a.tech_b)], a.tech_a)
    assert someone_elses.status_code == 403, someone_elses.text  # not named on it
    assert (await decide(world, a, waiting, rows[str(a.tech_a)], a.tech_a)).status_code == 200
    assert (await decide(world, a, waiting, rows[str(a.tech_b)], a.tech_b)).status_code == 200
    assert (await current(world, a, waiting))["status"] == "build_in_progress"


async def test_a_role_nobody_holds_goes_to_the_administrators(world: World) -> None:
    a = world.a
    waiting = await to_waiting(world, a, await a_release(world, a))  # no release manager set
    rows = await approvals(world, a, waiting)
    assert [(r["approver_id"], r["route_reason"]) for r in rows] == [(None, "no_holder")]
    assert (await decide(world, a, waiting, rows[0], a.tech_a)).status_code == 403
    assert (await decide(world, a, waiting, rows[0], a.admin)).status_code == 200  # approve_any
    assert (await current(world, a, waiting))["status"] == "build_in_progress"


async def test_canceling_closes_the_open_approvals(world: World) -> None:
    a = world.a
    waiting = await to_waiting(world, a, await a_release(world, a))
    assert [r["state"] for r in await approvals(world, a, waiting)] == ["pending"]
    canceled = await moved(world, a, waiting, "closure_canceled", reason_text="Not needed")
    assert canceled["status_category"] == "canceled"
    assert [r["state"] for r in await approvals(world, a, waiting)] == ["not_needed"]


async def _all_level_waiting(world: World) -> dict[str, Any]:
    """An "all" level naming tech_a and the release manager, opened with no manager yet."""
    a = world.a
    for person in (a.tech_a, a.tech_b):
        await assign_system_role(world.db.admin_url, a.tenant, person, "release_manager")
    await planning_levels(
        world,
        a,
        [
            {
                "rule": "all",
                "approvers": [{"user_id": str(a.tech_a)}, {"role": "release_manager"}],
            }
        ],
    )
    waiting = await to_waiting(world, a, await a_release(world, a))
    assert {(r["approver_id"], r["route_reason"]) for r in await approvals(world, a, waiting)} == {
        (str(a.tech_a), None),
        (None, "no_holder"),
    }
    return waiting


async def _name_manager(world: World, item: dict[str, Any], person: uuid.UUID) -> None:
    fresh = await current(world, world.a, item)
    named = await put_role(
        world, world.a, item, "release_manager", users=[person], version=fresh["version"]
    )
    assert named.status_code == 200, named.text


async def test_qa_p5_05_on_an_all_level_a_late_joiner_must_decide_too(world: World) -> None:
    """QA P5-05/P5-08 (the coordinator's rule (1)): a role's holder named after the level
    opened joins it as an ordinary row, so an "all" level passes only once they approve too.
    The administrators' row, opened only because nobody held the role, is not needed then."""
    a = world.a
    waiting = await _all_level_waiting(world)
    await _name_manager(world, waiting, a.tech_b)
    rows = {r["approver_id"]: r for r in await approvals(world, a, waiting)}
    assert rows[None]["state"] == "not_needed"  # the gap it stood for is filled
    assert (await decide(world, a, waiting, rows[str(a.tech_a)], a.tech_a)).status_code == 200
    assert (await current(world, a, waiting))["status"] == "planning_waiting_approval"
    assert (await decide(world, a, waiting, rows[str(a.tech_b)], a.tech_b)).status_code == 200
    assert (await current(world, a, waiting))["status"] != "planning_waiting_approval"


async def test_qa_p5_05_someone_who_already_approved_is_not_asked_again(world: World) -> None:
    """Lane B's review of #876: tech_a approved, then holds the role too; no second row."""
    a = world.a
    waiting = await _all_level_waiting(world)
    first = next(r for r in await approvals(world, a, waiting) if r["approver_id"] == str(a.tech_a))
    assert (await decide(world, a, waiting, first, a.tech_a)).status_code == 200
    assert (await current(world, a, waiting))["status"] == "planning_waiting_approval"
    await _name_manager(world, waiting, a.tech_a)
    rows = await approvals(world, a, waiting)
    assert [r["state"] for r in rows if r["approver_id"] == str(a.tech_a)] == ["approved"]
    # The gap is filled by someone who already approved: the level passes with no more asks.
    assert next(r for r in rows if r["approver_id"] is None)["state"] == "not_needed"
    assert (await current(world, a, waiting))["status"] != "planning_waiting_approval"


async def test_qa_p5_05_a_fallback_an_admin_decided_stands(world: World) -> None:
    """The coordinator: only a PENDING fallback row is withdrawn when the role is filled. One an
    administrator already approved stands and counts; nobody joins for that slot."""
    a = world.a
    waiting = await _all_level_waiting(world)
    rows = {r["approver_id"]: r for r in await approvals(world, a, waiting)}
    assert (await decide(world, a, waiting, rows[None], a.admin)).status_code == 200
    await _name_manager(world, waiting, a.tech_b)
    after = {r["approver_id"]: r for r in await approvals(world, a, waiting)}
    assert after[None]["state"] == "approved"  # the decision stands, never rewritten
    assert str(a.tech_b) not in after  # no joiner for the slot already decided
    assert (await current(world, a, waiting))["status"] == "planning_waiting_approval"
    assert (await decide(world, a, waiting, after[str(a.tech_a)], a.tech_a)).status_code == 200
    assert (await current(world, a, waiting))["status"] != "planning_waiting_approval"


async def test_qa_p5_05_a_withdrawn_fallback_is_audited(world: World) -> None:
    """The coordinator: the fallback made not needed is audited, with the role change as why."""
    a = world.a
    waiting = await _all_level_waiting(world)
    await _name_manager(world, waiting, a.tech_b)
    found = await world.sql(
        "SELECT details->>'source' AS source, client FROM audit_entries WHERE tenant_id = $1 "
        "AND action = 'release.approval_fallback_not_needed' AND object_id::text = $2",
        a.tenant,
        waiting["id"],
    )
    # The request's own facts reached the service's audit (lane B): the console, not a worker.
    assert [(r["source"], r["client"]) for r in found] == [("role_change", "console")]


async def test_vmqa_51_the_requester_role_reaches_the_requester_under_d223(world: World) -> None:
    """VMQA-51 makes a release's requester role its requester (record_roles), so a level naming
    that role now reaches them. D-223's segregation still holds: refused, routed to the
    administrators with the reason, unless the stage's self-approval allows it."""
    a = world.a
    await approvers(world, a, a.tech_a)
    by_role = [{"rule": "any", "approvers": [{"role": "requester"}]}]
    await planning_levels(world, a, by_role)
    made = await new_release(world, a, a.admin, requester_id=str(a.tech_a))
    assert made.status_code == 201, made.text
    blocked = await to_waiting(world, a, made.json())
    assert [(r["approver_id"], r["route_reason"]) for r in await approvals(world, a, blocked)] == [
        (None, "self_approval_blocked")
    ]

    await planning_levels(world, a, by_role, self_approval=True)
    again = await new_release(world, a, a.admin, requester_id=str(a.tech_a))
    assert again.status_code == 201, again.text
    allowed = await to_waiting(world, a, again.json())
    rows = await approvals(world, a, allowed)
    assert [(r["approver_id"], r["route_reason"]) for r in rows] == [(str(a.tech_a), None)]
    assert (await decide(world, a, allowed, rows[0], a.tech_a)).status_code == 200
