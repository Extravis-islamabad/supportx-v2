"""0243: someone who leaves an approving role leaves the waiting approval too.

A level opens with its roles' holders (REQ-REL-023 AC2) and a new holder joins it later (QA
P5-05). Before 0243 the one who left kept their open row and could still decide. Now their open
row closes (not needed), audited and announced; with lane B's plan approval and the
coordinator's two:
- only rows a role opened close; one named directly, a fallback, or a row from before 0243
  (no source) never does (condition 6, a known residual);
- someone still on the level another way (another role, named directly) keeps their row;
- decided rows are never touched;
- a delegate's row goes with the person they act for, and stays while that person holds it;
- a swap joins the new holder first, so no fallback opens in between;
- a level everyone left falls back to the administrators;
- the level's rule is applied again: an "all" level may complete, a majority's tie rejects;
- a decision on a closed row is refused (409), and a decision racing a removal never both win.
"""

import asyncio
import json
import uuid
from typing import Any

import httpx

from tests.db.test_changes_api import CHG, a_change, move
from tests.db.test_incidents_api import CONSOLE, Org, World, world

__all__ = ["world"]  # the fixture, re-used

AWAITING = "submission_awaiting_acceptance"


async def _levels(world: World, org: Org, rule: str, approvers: list[dict[str, str]]) -> None:
    current = (await world.call("GET", f"{CHG}/settings", org, org.admin)).json()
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
                "levels": [{"rule": rule, "approvers": approvers}],
            }
        },
        headers={"If-Match": f'"{current["version"]}"', **CONSOLE},
    )
    assert saved.status_code == 200, saved.text


async def _line_managers(
    world: World, org: Org, item: dict[str, Any], users: list[uuid.UUID]
) -> None:
    fresh = (await world.call("GET", f"{CHG}/{item['id']}", org, org.admin)).json()
    saved = await world.call(
        "PUT",
        f"{CHG}/{item['id']}/roles/line_manager",
        org,
        org.admin,
        json={"user_ids": [str(u) for u in users], "group_ids": []},
        headers={"If-Match": f'"{fresh["version"]}"', **CONSOLE},
    )
    assert saved.status_code == 200, saved.text


async def _opened_with(
    world: World, org: Org, holders: list[uuid.UUID], rule: str = "any", **extra: str
) -> dict[str, Any]:
    """A change whose submission level opened with these line managers."""
    await _levels(world, org, rule, [{"role": "line_manager"}, *([extra] if extra else [])])
    item = await a_change(world, org)
    await _line_managers(world, org, item, holders)
    fresh = (await world.call("GET", f"{CHG}/{item['id']}", org, org.admin)).json()
    assert (await move(world, org, fresh, AWAITING)).status_code == 200
    return item


async def _rows(world: World, org: Org, item: dict[str, Any]) -> list[dict[str, Any]]:
    shown = await world.call("GET", f"{CHG}/{item['id']}/approvals", org, org.admin)
    assert shown.status_code == 200, shown.text
    return list(shown.json()["items"])


def _of(rows: list[dict[str, Any]], person: uuid.UUID | None) -> dict[str, Any]:
    return next(r for r in rows if r["approver_id"] == (str(person) if person else None))


async def _decide(
    world: World,
    org: Org,
    item: dict[str, Any],
    row: dict[str, Any],
    who: uuid.UUID,
    decision: str,
) -> httpx.Response:
    return await world.call(
        "POST",
        f"{CHG}/{item['id']}/approvals/{row['id']}/decision",
        org,
        who,
        json={"decision": decision, "comment": "ok" if decision == "reject" else None},
        headers={"If-Match": f'"{row["version"]}"', **CONSOLE},
    )


async def _stage(world: World, org: Org, item: dict[str, Any]) -> str:
    return str((await world.call("GET", f"{CHG}/{item['id']}", org, org.admin)).json()["stage"])


async def test_a_removed_holder_leaves_audited_and_announced(world: World) -> None:
    a = world.a
    item = await _opened_with(world, a, [a.tech_a, a.tech_b])
    rows = await world.sql(
        "SELECT approver_id, source_kind, source_role FROM work_item_approvals "
        "WHERE tenant_id = $1 AND work_item_id = $2::uuid",
        a.tenant,
        item["id"],
    )
    assert {(r["approver_id"], r["source_kind"], r["source_role"]) for r in rows} == {
        (a.tech_a, "role", "line_manager"),
        (a.tech_b, "role", "line_manager"),
    }
    left = _of(await _rows(world, a, item), a.tech_a)
    await _line_managers(world, a, item, [a.tech_b])
    after = await _rows(world, a, item)
    assert {(r["approver_id"], r["state"]) for r in after} == {
        (str(a.tech_a), "not_needed"),
        (str(a.tech_b), "pending"),
    }
    audited = await world.sql(
        "SELECT details->>'approver_id' AS who, details->>'source' AS source FROM audit_entries "
        "WHERE tenant_id = $1 AND action = 'change.approver_removed_from_role' "
        "AND object_id::text = $2",
        a.tenant,
        item["id"],
    )
    assert [(r["who"], r["source"]) for r in audited] == [(str(a.tech_a), "role_change")]
    events = await world.sql(
        "SELECT envelope->'payload' AS p FROM outbox_events WHERE tenant_id = $1 "
        "AND event_type = 'work_items.approval.changed' "
        "AND envelope->'payload'->>'approval_id' = $2",
        a.tenant,
        left["id"],
    )
    # Lane B's (5): the "closed" event drops it live from the person's list and the record.
    changes = [json.loads(e["p"])["change"] for e in events]
    assert changes == ["opened", "closed"]
    refused = await _decide(world, a, item, left, a.tech_a, "approve")
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "approval_closed"


async def test_a_swap_joins_the_new_holder_first_and_never_falls_back(world: World) -> None:
    """The coordinator's swap rule: X -> Y in one save never leaves the level empty."""
    a = world.a
    item = await _opened_with(world, a, [a.tech_a])
    await _line_managers(world, a, item, [a.tech_b])
    after = await _rows(world, a, item)
    assert {(r["approver_id"], r["state"]) for r in after} == {
        (str(a.tech_a), "not_needed"),
        (str(a.tech_b), "pending"),
    }  # and no administrators' row
    order = await world.sql(
        "SELECT envelope->'payload'->>'change' AS change, "
        "envelope->'payload'->>'approver_id' AS who FROM outbox_events "
        "WHERE tenant_id = $1 AND event_type = 'work_items.approval.changed' "
        "AND envelope->'payload'->>'work_item_id' = $2 ORDER BY created_at, id",
        a.tenant,
        item["id"],
    )
    assert [(r["change"], r["who"]) for r in order][-2:] == [
        ("opened", str(a.tech_b)),
        ("closed", str(a.tech_a)),
    ]


async def test_a_level_everyone_left_falls_back_to_the_administrators(world: World) -> None:
    a = world.a
    item = await _opened_with(world, a, [a.tech_a])
    await _line_managers(world, a, item, [])
    after = await _rows(world, a, item)
    assert {(r["approver_id"], r["state"], r["route_reason"]) for r in after} == {
        (str(a.tech_a), "not_needed", None),
        (None, "pending", "no_holder"),
    }
    assert await _stage(world, a, item) == "submission"  # still waiting, never decided


async def test_someone_still_named_another_way_keeps_their_row(world: World) -> None:
    a = world.a
    item = await _opened_with(world, a, [a.tech_a], user_id=str(a.tech_a))
    await _line_managers(world, a, item, [a.tech_b])
    after = await _rows(world, a, item)
    assert _of(after, a.tech_a)["state"] == "pending"  # still named directly
    # Nobody left, so the full level gains nobody either (QA P5-05: only a gap is filled).
    assert [r["approver_id"] for r in after] == [str(a.tech_a)]


async def test_a_decided_row_stays_and_an_all_level_completes(world: World) -> None:
    """Lane B's (2): one who already approved keeps their decision; once the only other holder
    leaves, the "all" level has everyone it needs and passes without another decision."""
    a = world.a
    item = await _opened_with(world, a, [a.tech_a, a.tech_b], rule="all")
    mine = _of(await _rows(world, a, item), a.tech_a)
    assert (await _decide(world, a, item, mine, a.tech_a, "approve")).status_code == 200
    await _line_managers(world, a, item, [a.tech_a])
    after = await _rows(world, a, item)
    assert (_of(after, a.tech_a)["state"], _of(after, a.tech_b)["state"]) == (
        "approved",
        "not_needed",
    )
    assert await _stage(world, a, item) == "planning"


async def test_a_majority_left_split_rejects_under_the_tie_rule(world: World) -> None:
    """Lane B's (2): not needed leaves the count; 1 to 1 of 2 is a tie, which rejects (D-146)."""
    a = world.a
    current = (await world.call("GET", f"{CHG}/settings", a, a.admin)).json()
    relaxed = await world.call(  # a rejection closes the change: no closure code asked here
        "PATCH",
        f"{CHG}/settings/closure",
        a,
        a.admin,
        json={"close_requires": []},
        headers={"If-Match": f'"{current["version"]}"', **CONSOLE},
    )
    assert relaxed.status_code == 200, relaxed.text
    item = await _opened_with(world, a, [a.tech_a, a.tech_b, a.tech_c], rule="majority")
    rows = await _rows(world, a, item)
    assert (await _decide(world, a, item, _of(rows, a.tech_a), a.tech_a, "approve")).is_success
    assert (await _decide(world, a, item, _of(rows, a.tech_b), a.tech_b, "reject")).is_success
    assert await _stage(world, a, item) == "submission"  # 1 to 1 of 3: still open
    await _line_managers(world, a, item, [a.tech_a, a.tech_b])
    now = (await world.call("GET", f"{CHG}/{item['id']}", a, a.admin)).json()
    assert now["status"] == "submission_rejected"


async def test_a_delegate_goes_with_the_person_they_act_for(world: World) -> None:
    """The coordinator's delegates: the row's person is the one acted for."""
    a = world.a
    item = await _opened_with(world, a, [a.tech_a, a.tech_b])
    # tech_c acts for tech_a; tech_a acts for tech_b (a delegation moved each row).
    for delegate, principal in ((a.tech_c, a.tech_a), (a.tech_a, a.tech_b)):
        await world.sql(
            "UPDATE work_item_approvals SET approver_id = $1, on_behalf_of_id = $2 "
            "WHERE tenant_id = $3 AND work_item_id = $4::uuid AND approver_id = $2",
            delegate,
            principal,
            a.tenant,
            item["id"],
        )
    await _line_managers(world, a, item, [a.tech_b])  # tech_a leaves the role
    rows = await world.sql(
        "SELECT on_behalf_of_id, state FROM work_item_approvals "
        "WHERE tenant_id = $1 AND work_item_id = $2::uuid",
        a.tenant,
        item["id"],
    )
    assert {(r["on_behalf_of_id"], r["state"]) for r in rows} == {
        (a.tech_a, "not_needed"),  # the delegate for the one who left: gone
        (a.tech_b, "pending"),  # the one who left, acting for one who stays: kept
    }


async def test_rows_without_a_source_are_never_closed(world: World) -> None:
    """Lane B's (6): rows opened before 0243 keep today's behaviour (a known residual)."""
    a = world.a
    item = await _opened_with(world, a, [a.tech_a, a.tech_b])
    await world.sql(
        "UPDATE work_item_approvals SET source_kind = NULL, source_role = NULL "
        "WHERE tenant_id = $1 AND work_item_id = $2::uuid",
        a.tenant,
        item["id"],
    )
    await _line_managers(world, a, item, [a.tech_b])
    assert _of(await _rows(world, a, item), a.tech_a)["state"] == "pending"


async def test_a_decision_racing_a_removal_never_both_win(world: World) -> None:
    """Lane B's (3): the row is locked by both; whichever is second sees the first."""
    a = world.a
    item = await _opened_with(world, a, [a.tech_a, a.tech_b], rule="all")
    mine = _of(await _rows(world, a, item), a.tech_a)
    decided, _ = await asyncio.gather(
        _decide(world, a, item, mine, a.tech_a, "approve"),
        _line_managers(world, a, item, [a.tech_b]),
        return_exceptions=False,
    )
    state = _of(await _rows(world, a, item), a.tech_a)["state"]
    if decided.status_code == 200:
        assert state == "approved"  # decided first: the removal left the decision alone
    else:
        assert decided.status_code == 409, decided.text
        assert state == "not_needed"


async def test_a_role_code_is_never_reused(world: World) -> None:
    """A row keeps its role's code; a disabled role's code is never given to a new one."""
    a = world.a
    added: list[str] = []

    async def version() -> str:
        return f'"{(await world.call("GET", f"{CHG}/settings", a, a.admin)).json()["version"]}"'

    for name in ("Reviewer", "Reviewer two"):
        made = await world.call(
            "POST",
            f"{CHG}/settings/roles",
            a,
            a.admin,
            json={"labels": {"en": name}},
            headers={"If-Match": await version(), **CONSOLE},
        )
        assert made.status_code == 201, made.text
        added.append(made.headers["Location"].rsplit("/", 1)[-1])
        if len(added) == 1:  # the first is retired before the second is added
            off = await world.call(
                "PATCH",
                f"{CHG}/settings/roles/{added[0]}",
                a,
                a.admin,
                json={"disabled": True},
                headers={"If-Match": await version(), **CONSOLE},
            )
            assert off.status_code == 200, off.text
    assert added[0] != added[1]
    kept = await world.sql(
        "SELECT code FROM work_item_role_defs WHERE tenant_id = $1 AND code = $2",
        a.tenant,
        added[0],
    )
    assert len(kept) == 1  # the disabled role keeps its row, so its code stays taken
