"""D-223: nobody approves their own request through a group they belong to (Haider, 2026-12-14).

Real PostgreSQL with RLS. A request stage that asks a support group's members never names the
requester (or the person it is for) through that group: they are refused and audited
(`service_request.approver_refused_own_group`), and the group's other members decide. A group
whose only member is the requester asks its lead instead; with no usable lead, the approval
administrators, with the D-223 reason. Never approved automatically.
"""

import uuid
from typing import Any

from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_approvals_api import approvals, decide
from tests.db.test_incidents_api import CONSOLE, Org, World, problem
from tests.db.test_service_requests_api import an_item, raise_request

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world"]  # the fixtures, re-used

REFUSED = "service_request.approver_refused_own_group"
SELF_APPROVED = "service_request.approval_self_approved"


async def _group(
    world: World, org: Org, members: list[uuid.UUID], lead: uuid.UUID | None
) -> uuid.UUID:
    group = uuid.uuid4()
    [desk] = await world.sql("SELECT desk_id FROM support_groups WHERE id = $1", org.ga)
    await world.sql(
        "INSERT INTO support_groups (id, tenant_id, name, desk_id, lead_id)"
        " VALUES ($1, $2, $3, $4, $5)",
        group,
        org.tenant,
        f"D-223 {group.hex[:6]}",
        desk["desk_id"],
        lead,
    )
    for person in members:
        await world.sql(
            "INSERT INTO group_members (tenant_id, group_id, user_id) VALUES ($1, $2, $3)",
            org.tenant,
            group,
            person,
        )
    return group


async def _raised(
    world: World, org: Org, group: uuid.UUID, *, self_approval: bool = False
) -> dict[str, Any]:
    approval: dict[str, Any] = {
        "approvers": [{"kind": "group", "group_id": str(group)}],
        "rule": "any",
    }
    if self_approval:
        approval["self_approval"] = True
    item = await an_item(world, org, approval=approval)
    made = await raise_request(
        world, org, org.requester, catalog_item_id=item["id"], answers={"model": "air"}
    )
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _audited(world: World, org: Org, record: dict[str, Any], action: str) -> list[Any]:
    return await world.sql(
        "SELECT details FROM audit_entries WHERE tenant_id = $1 AND action = $2 AND object_id = $3",
        org.tenant,
        action,
        record["id"],
    )


async def _refusals(world: World, org: Org, record: dict[str, Any]) -> list[Any]:
    return await _audited(world, org, record, REFUSED)


async def test_d223_the_requester_is_refused_and_audited_the_peers_decide(world: World) -> None:
    a = world.a
    group = await _group(world, a, [a.requester, a.tech_a], lead=None)
    record = await _raised(world, a, group)
    people = {e["approver_id"] for e in await approvals(world, a, a.admin, record)}
    assert str(a.tech_a) in people
    assert str(a.requester) not in people
    [entry] = await _refusals(world, a, record)
    assert str(a.requester) in str(entry["details"])
    assert str(group) in str(entry["details"])


async def test_d223_a_sole_member_goes_to_the_group_lead_never_approved(world: World) -> None:
    a = world.a
    group = await _group(world, a, [a.requester], lead=a.tech_b)
    record = await _raised(world, a, group)
    entries = await approvals(world, a, a.admin, record)
    assert [(e["approver_id"], e["state"]) for e in entries] == [(str(a.tech_b), "pending")]
    assert entries[0]["route_reason"] == "own_request_via_group"
    assert len(await _refusals(world, a, record)) == 1


async def test_d223_with_no_usable_lead_the_administrators_decide(world: World) -> None:
    a = world.a
    for lead in (None, a.requester):  # no lead; the requester leads their own group
        group = await _group(world, a, [a.requester], lead=lead)
        record = await _raised(world, a, group)
        entries = await approvals(world, a, a.admin, record)
        assert [
            (e["approver_id"], e["origin"], e["state"], e["route_reason"]) for e in entries
        ] == [(None, "administrators", "pending", "own_request_via_group")]


async def _change_level_asks(world: World, org: Org, group: uuid.UUID) -> None:
    version = (await world.call("GET", "/changes/settings", org, org.admin)).json()["version"]
    response = await world.call(
        "PUT",
        "/changes/settings/stages/submission/approvals",
        org,
        org.admin,
        json={
            "approvals": {
                "raised_by": "submission_awaiting_acceptance",
                "approved": "submission_accepted",
                "rejected": "submission_rejected",
                "levels": [{"approvers": [{"group_id": str(group)}]}],
            }
        },
        headers={"If-Match": f'"{version}"', **CONSOLE},
    )
    assert response.status_code == 200, response.text


async def _raised_change(world: World, org: Org, requester: uuid.UUID) -> tuple[str, list[Any]]:
    from tests.db.test_changes_api import move, new_change  # noqa: PLC0415 - shared helpers

    made = await new_change(world, org, org.admin, requester_id=str(requester))
    assert made.status_code == 201, made.text
    moved = await move(world, org, made.json(), "submission_awaiting_acceptance")
    assert moved.status_code == 200, moved.text
    listed = await world.call("GET", f"/changes/{made.json()['id']}/approvals", org, org.admin)
    return made.json()["id"], list(listed.json()["items"])


async def test_d223_a_change_level_refuses_the_requester_through_their_group(world: World) -> None:
    a = world.a
    group = await _group(world, a, [a.tech_b, a.tech_a], lead=None)
    await _change_level_asks(world, a, group)
    change_id, rows = await _raised_change(world, a, a.tech_b)
    named = {r["approver_id"] for r in rows if r["origin"] == "named"}
    assert str(a.tech_a) in named
    assert str(a.tech_b) not in named
    [audit] = await world.sql(
        "SELECT details FROM audit_entries WHERE tenant_id = $1 AND action = $2 AND object_id = $3",
        a.tenant,
        "change.approver_refused_own_group",
        change_id,
    )
    assert str(a.tech_b) in str(audit["details"])


async def test_d223_joined_the_group_while_waiting_is_refused_at_decision(world: World) -> None:
    """A row that names the requester (from before D-223, or as they joined the group while the
    level waited) is refused when they decide it: 403 approval_own_request."""
    a = world.a
    group = await _group(world, a, [a.tech_a], lead=None)
    await _change_level_asks(world, a, group)
    change_id, rows = await _raised_change(world, a, a.tech_c)
    [row] = [r for r in rows if r["approver_id"] == str(a.tech_a)]
    # The requester joins the group while the level waits, and holds a row (as before D-223).
    await world.sql(
        "INSERT INTO group_members (tenant_id, group_id, user_id) VALUES ($1, $2, $3)",
        a.tenant,
        group,
        a.tech_c,
    )
    await world.sql(
        "UPDATE work_item_approvals SET approver_id = $1 WHERE id = $2",
        a.tech_c,
        uuid.UUID(row["id"]),
    )
    decided = await world.call(
        "POST",
        f"/changes/{change_id}/approvals/{row['id']}/decision",
        a,
        a.tech_c,
        json={"decision": "approve", "comment": None, "private": False},
        headers={"If-Match": f'"{row["version"]}"', **CONSOLE},
    )
    assert problem(decided) == (403, "approval_own_request")


async def test_d223_answer_the_item_flag_lets_the_requester_decide_through_their_group(
    world: World,
) -> None:
    """Haider, 2026-12-15: with "self-approval allowed" on the item, the flag wins.

    The requester reached through their own group is asked like the peers, nobody is refused,
    and their decision is audited as self-approved.
    """
    a = world.a
    group = await _group(world, a, [a.requester, a.tech_a], lead=None)
    record = await _raised(world, a, group, self_approval=True)
    mine = [
        e
        for e in await approvals(world, a, a.requester, record)
        if e["approver_id"] == str(a.requester)
    ]
    assert len(mine) == 1
    assert await _refusals(world, a, record) == []
    decided = await decide(world, a, a.requester, record, mine[0], "approve")
    assert decided.status_code == 200, decided.text
    assert decided.json()["self_approved"] is True
    [entry] = await _audited(world, a, record, SELF_APPROVED)
    assert record["display_id"] in str(entry["details"])


async def test_d223_answer_a_direct_self_approval_is_audited_too(world: World) -> None:
    """Every self-approval is audited with the tag, named in person as through a group."""
    a = world.a
    item = await an_item(
        world,
        a,
        approval={
            "approvers": [{"kind": "person", "person_id": str(a.requester)}],
            "self_approval": True,
        },
    )
    made = await raise_request(
        world, a, a.requester, catalog_item_id=item["id"], answers={"model": "air"}
    )
    record = dict(made.json())
    [entry] = await approvals(world, a, a.requester, record)
    decided = await decide(world, a, a.requester, record, entry, "approve")
    assert decided.status_code == 200, decided.text
    assert len(await _audited(world, a, record, SELF_APPROVED)) == 1


async def test_d223_answer_an_own_side_rejection_is_not_audited_as_self_approved(
    world: World,
) -> None:
    """Lane B's #964 note: the tag is for approvals; a requester rejecting their own isn't one."""
    a = world.a
    item = await an_item(
        world,
        a,
        approval={
            "approvers": [{"kind": "person", "person_id": str(a.requester)}],
            "self_approval": True,
        },
    )
    made = await raise_request(
        world, a, a.requester, catalog_item_id=item["id"], answers={"model": "air"}
    )
    record = dict(made.json())
    [entry] = await approvals(world, a, a.requester, record)
    rejected = await decide(
        world, a, a.requester, record, entry, "reject", comment="Not needed after all"
    )
    assert rejected.status_code == 200, rejected.text
    assert await _audited(world, a, record, SELF_APPROVED) == []
