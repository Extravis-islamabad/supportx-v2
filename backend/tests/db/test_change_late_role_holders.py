"""QA P5-05: people who hold an approving role only after its level opened join it.

A level opens with its roles' holders at that moment; one that found nobody waited on the
administrators alone, and naming a holder afterwards left it there. A change raised by its only
administrator (who, as requester, may not approve it) waited for good. Now the new holder gets
their own row and decides it; the administrators' row stays.
"""

import json
from typing import Any

from sqlalchemy import text

from app.core.tenancy import TenantContext
from tests.db.test_changes_api import CHG, a_change, move
from tests.db.test_incidents_api import CONSOLE, Org, World, world

__all__ = ["world"]  # the fixture, re-used


async def _rows(world: World, org: Org, item: dict[str, Any]) -> list[dict[str, Any]]:
    shown = await world.call("GET", f"{CHG}/{item['id']}/approvals", org, org.admin)
    return list(shown.json()["items"])


async def test_qa_p5_05_a_role_holder_named_later_joins_the_waiting_level(world: World) -> None:
    a = world.a
    item = await a_change(world, a)
    assert (await move(world, a, item, "submission_awaiting_acceptance")).status_code == 200
    before = await _rows(world, a, item)
    assert [(r["approver_id"], r["route_reason"]) for r in before] == [(None, "no_holder")]
    fresh = (await world.call("GET", f"{CHG}/{item['id']}", a, a.admin)).json()
    named = await world.call(
        "PUT",
        f"{CHG}/{item['id']}/roles/line_manager",
        a,
        a.admin,
        json={"user_ids": [str(a.tech_a)], "group_ids": []},
        headers={"If-Match": f'"{fresh["version"]}"', **CONSOLE},
    )
    assert named.status_code == 200, named.text
    after = await _rows(world, a, item)
    assert {r["approver_id"] for r in after} == {None, str(a.tech_a)}  # the admins' row stays
    joined = next(r for r in after if r["approver_id"] == str(a.tech_a))
    decided = await world.call(
        "POST",
        f"{CHG}/{item['id']}/approvals/{joined['id']}/decision",
        a,
        a.tech_a,
        json={"decision": "approve", "comment": None},
        headers={"If-Match": f'"{joined["version"]}"', **CONSOLE},
    )
    assert decided.status_code == 200, decided.text
    now = (await world.call("GET", f"{CHG}/{item['id']}", a, a.admin)).json()
    assert now["stage"] == "planning"  # accepted, and on to planning


async def test_qa_p5_05_a_holder_who_may_not_approve_does_not_join(world: World) -> None:
    """The same rules as opening: the requester never joins their own change's level."""
    a = world.a
    item = await a_change(world, a)  # its requester: a.requester
    assert (await move(world, a, item, "submission_awaiting_acceptance")).status_code == 200
    fresh = (await world.call("GET", f"{CHG}/{item['id']}", a, a.admin)).json()
    named = await world.call(
        "PUT",
        f"{CHG}/{item['id']}/roles/line_manager",
        a,
        a.admin,
        json={"user_ids": [str(a.requester)], "group_ids": []},
        headers={"If-Match": f'"{fresh["version"]}"', **CONSOLE},
    )
    assert named.status_code == 200, named.text
    assert [r["approver_id"] for r in await _rows(world, a, item)] == [None]


async def _set_line_manager(world: World, org: Org, item: dict[str, Any], users: list[str]) -> None:
    fresh = (await world.call("GET", f"{CHG}/{item['id']}", org, org.admin)).json()
    set_ = await world.call(
        "PUT",
        f"{CHG}/{item['id']}/roles/line_manager",
        org,
        org.admin,
        json={"user_ids": users, "group_ids": []},
        headers={"If-Match": f'"{fresh["version"]}"', **CONSOLE},
    )
    assert set_.status_code == 200, set_.text


async def test_qa_p5_05_a_joiner_is_audited_and_announced(world: World) -> None:
    """The coordinator's (3) and (4): one audit entry per joiner, naming the role change as the
    source, and the same "opened" approval event a first-round approver gets: it drives the
    approvals card live and the approver's notification (change_notifications._opened)."""
    a = world.a
    item = await a_change(world, a)
    assert (await move(world, a, item, "submission_awaiting_acceptance")).status_code == 200
    await _set_line_manager(world, a, item, [str(a.tech_a)])
    joined = next(r for r in await _rows(world, a, item) if r["approver_id"] == str(a.tech_a))
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        audited = (
            (
                await session.execute(
                    text(
                        "SELECT details FROM audit_entries WHERE action = 'change.approver_joined' "
                        "AND object_id = :r"
                    ),
                    {"r": item["id"]},
                )
            )
            .scalars()
            .all()
        )
    assert len(audited) == 1
    assert (audited[0]["approver_id"], audited[0]["source"]) == (str(a.tech_a), "role_change")
    rows = await world.sql(
        "SELECT envelope->'payload' AS p FROM outbox_events WHERE tenant_id = $1 "
        "AND event_type = 'work_items.approval.changed' "
        "AND envelope->'payload'->>'approval_id' = $2",
        a.tenant,
        joined["id"],
    )
    events = [json.loads(r["p"]) for r in rows]
    assert [(e["change"], e["state"], e["approver_id"]) for e in events] == [
        ("opened", "pending", str(a.tech_a))
    ]


async def test_qa_p5_05_removal_closes_their_row_and_falls_back(world: World) -> None:
    """The coordinator's (2), since 0243: taking the only holder off the role closes their open
    row (not needed) and rewrites no other row. The joiner had withdrawn the administrators' row,
    so the level, left with nobody, falls back to them again (a new row, no holder)."""
    a = world.a
    item = await a_change(world, a)
    assert (await move(world, a, item, "submission_awaiting_acceptance")).status_code == 200
    await _set_line_manager(world, a, item, [str(a.tech_a)])
    before = await _rows(world, a, item)
    await _set_line_manager(world, a, item, [])
    after = await _rows(world, a, item)
    assert [r["id"] for r in after][: len(before)] == [r["id"] for r in before]
    assert [(r["approver_id"], r["state"], r["route_reason"]) for r in after] == [
        (None, "not_needed", "no_holder"),  # withdrawn when tech_a joined, left as it was
        (str(a.tech_a), "not_needed", None),
        (None, "pending", "no_holder"),
    ]


async def test_qa_p5_05_a_decided_level_never_gains_joiners(world: World) -> None:
    """The coordinator's (5): once the level passed, a new holder joins nothing."""
    a = world.a
    item = await a_change(world, a)
    assert (await move(world, a, item, "submission_awaiting_acceptance")).status_code == 200
    await _set_line_manager(world, a, item, [str(a.tech_a)])
    joined = next(r for r in await _rows(world, a, item) if r["approver_id"] == str(a.tech_a))
    decided = await world.call(
        "POST",
        f"{CHG}/{item['id']}/approvals/{joined['id']}/decision",
        a,
        a.tech_a,
        json={"decision": "approve", "comment": None},
        headers={"If-Match": f'"{joined["version"]}"', **CONSOLE},
    )
    assert decided.status_code == 200, decided.text
    settled = await _rows(world, a, item)
    await _set_line_manager(world, a, item, [str(a.tech_a), str(a.tech_b)])
    assert len(await _rows(world, a, item)) == len(settled)


async def test_item_87_someone_who_names_themselves_does_not_join(world: World) -> None:
    """Haider's item 87, option (a): naming yourself a role holder is not a way to approve
    through the role (before or after the level opens); someone else naming you is."""
    a = world.a
    item = await a_change(world, a)
    assert (await move(world, a, item, "submission_awaiting_acceptance")).status_code == 200
    await _set_line_manager(world, a, item, [str(a.admin)])  # the admin names themselves
    assert [r["approver_id"] for r in await _rows(world, a, item)] == [None]
    preview = await world.call(
        "GET", f"{CHG}/{item['id']}/approvals/preview?stage=submission", a, a.admin
    )
    assert preview.status_code == 200, preview.text
    left_out = {b["user_id"]: b["reason"] for b in preview.json()["barred"]}
    assert left_out == {str(a.admin): "segregation_of_duties"}


async def _refusals(world: World, a: Org, item: dict[str, Any]) -> list[Any]:
    return list(
        await world.sql(
            "SELECT details->>'approver_id' AS who, details->>'source' AS source "
            "FROM audit_entries WHERE tenant_id = $1 "
            "AND action = 'change.approver_refused_self_named' AND object_id::text = $2",
            a.tenant,
            item["id"],
        )
    )


async def test_d216_a_self_named_approver_is_refused_and_audited_once(world: World) -> None:
    """D-216 (item 87): refused AND audited. Naming yourself to a role a waiting level names
    writes one refusal entry; a later unrelated save of the same role does not repeat it."""
    a = world.a
    item = await a_change(world, a)
    assert (await move(world, a, item, "submission_awaiting_acceptance")).status_code == 200
    await _set_line_manager(world, a, item, [str(a.admin)])  # the admin names themselves
    first = await _refusals(world, a, item)
    assert [(r["who"], r["source"]) for r in first] == [(str(a.admin), "role_change")]
    await _set_line_manager(world, a, item, [str(a.admin), str(a.tech_b)])  # someone else added
    assert len(await _refusals(world, a, item)) == 1  # not audited again


async def test_d216_a_self_named_holder_is_audited_when_the_level_opens(world: World) -> None:
    """D-216: named themselves before the level opened; refused and audited as it opens."""
    a = world.a
    item = await a_change(world, a)
    await _set_line_manager(world, a, item, [str(a.admin)])  # before the level opens
    assert await _refusals(world, a, item) == []  # no level waits yet: nothing refused
    fresh = (await world.call("GET", f"{CHG}/{item['id']}", a, a.admin)).json()  # role saved
    assert (await move(world, a, fresh, "submission_awaiting_acceptance")).status_code == 200
    rows = await _refusals(world, a, item)
    assert [(r["who"], r["source"]) for r in rows] == [(str(a.admin), "level_opened")]


async def test_qa_p5_05_taking_a_change_as_its_owner_never_joins(world: World) -> None:
    """Lane B's review and item 87: a level naming the change owner, opened with nobody owning
    it; the technician who takes the change does not join, as a change's owner may never approve
    it (partial REQ-CHG-039: segregation bars the technician), so nothing is audited as joined
    either."""
    a = world.a
    current = (await world.call("GET", f"{CHG}/settings", a, a.admin)).json()
    levels = await world.call(
        "PUT",
        f"{CHG}/settings/stages/submission/approvals",
        a,
        a.admin,
        json={
            "approvals": {
                "raised_by": "submission_awaiting_acceptance",
                "approved": "submission_accepted",
                "rejected": "submission_rejected",
                "levels": [{"rule": "any", "approvers": [{"role": "change_owner"}]}],
            }
        },
        headers={"If-Match": f'"{current["version"]}"', **CONSOLE},
    )
    assert levels.status_code == 200, levels.text
    item = await a_change(world, a)
    assert (await move(world, a, item, "submission_awaiting_acceptance")).status_code == 200
    fresh = (await world.call("GET", f"{CHG}/{item['id']}", a, a.admin)).json()
    taken = await world.call(
        "POST",
        f"{CHG}/{item['id']}/take",
        a,
        a.tech_a,
        headers={"If-Match": f'"{fresh["version"]}"', **CONSOLE},
    )
    assert taken.status_code == 200, taken.text
    assert [r["approver_id"] for r in await _rows(world, a, item)] == [None]
    found = await world.sql(
        "SELECT 1 FROM audit_entries WHERE tenant_id = $1 "
        "AND action = 'change.approver_joined' AND object_id::text = $2",
        a.tenant,
        item["id"],
    )
    assert found == []
