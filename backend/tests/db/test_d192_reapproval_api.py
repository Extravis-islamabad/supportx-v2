"""D-189 and D-192: the charge is the approved estimate; a material edit after approval goes back.

Real PostgreSQL with RLS. The coordinator's conditions (2026-11-30):
- a price-moving edit restarts at stage 1, even when only stage 3 reads the cost;
- a non-price material edit restarts at the first stage that reads it; earlier stages are kept,
  shown as kept (`kept_from_id`), by the system, never as a new decision;
- a non-material edit never restarts; once fulfilment started, a material edit is refused;
- open tasks are cancelled and re-planned with new IDs;
- the charge is the approved figure: a later edit or catalogue price never moves it;
- with no approval, the estimate is approved at submission;
- `kept_from_id` stays inside its tenant.
"""

import json
import uuid
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.tenancy import TenantContext
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_approvals_api import approvals, decide, fresh
from tests.db.test_incidents_api import CONSOLE, Org, World, problem
from tests.db.test_item_price_api import MODEL
from tests.db.test_request_fulfilment_api import step
from tests.db.test_service_requests_api import an_item, raise_request

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixtures, used by name

SR = "/service-requests"
COLOUR = {
    "key": "colour",
    "label": {"en": "Colour"},
    "kind": "choice",
    "required": True,
    "options": ["grey", "blue"],
    "restarts_approval": True,
}
NOTE = {"key": "note", "label": {"en": "Note"}, "kind": "text", "required": False}


def _person(user: uuid.UUID) -> dict[str, Any]:
    return {"kind": "person", "person_id": str(user)}


async def _item(
    world: World,
    org: Org,
    stages: list[dict[str, Any]],
    **extra: Any,  # noqa: ANN401 - JSON item fields
) -> dict[str, Any]:
    return await an_item(
        world,
        org,
        questions=[MODEL, COLOUR, NOTE],
        price="500.00",
        max_quantity=5,
        approval={"approvers": stages[0]["approvers"], "stages": stages},
        **extra,
    )


async def _raised(world: World, org: Org, item: dict[str, Any]) -> dict[str, Any]:
    made = await raise_request(
        world, org, org.requester, catalog_item_id=item["id"],
        answers={"model": "air", "colour": "grey"},
    )  # fmt: skip
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _approve_all(world: World, org: Org, record: dict[str, Any]) -> None:
    """Every pending approval of the current round, by its approver, until none is left."""
    for _ in range(5):
        pending = [
            r for r in await approvals(world, org, org.admin, record) if r["state"] == "pending"
        ]
        if not pending:
            break
        for row in pending:
            approver = uuid.UUID(row["approver_id"])
            done = await decide(world, org, approver, record, row, "approve")
            assert done.status_code == 200, done.text
    assert (await fresh(world, org, record))["approval_status"] == "approved"


async def _change(world: World, org: Org, record: dict[str, Any], **body: Any) -> Any:  # noqa: ANN401 - JSON
    now = await fresh(world, org, record)
    return await world.call(
        "PATCH", f"{SR}/{record['id']}/answers", org, org.admin, json=body,
        headers={"If-Match": f'"{now["version"]}"', **CONSOLE},
    )  # fmt: skip


async def test_an_option_priced_edit_restarts_at_stage_1_even_when_only_stage_3_reads_cost(
    world: World,
) -> None:
    a = world.a
    item = await _item(world, a, [
        {"approvers": [_person(a.tech_a)]},
        {"approvers": [_person(a.tech_b)]},
        {
            "approvers": [_person(a.admin)],
            # Only this stage reads the cost: an automatic rule that never holds (D-192 cond. 1).
            "auto_rules": [
                {
                    "name": {"en": "Never"},
                    "condition": {"field": "estimated_cost", "op": "gt", "value": 1000000},
                }
            ],
        },
    ])  # fmt: skip
    record = await _raised(world, a, item)
    await _approve_all(world, a, record)
    changed = await _change(world, a, record, answers={"model": "pro"})  # +100: price moves
    assert changed.status_code == 200, changed.text
    rows = await approvals(world, a, a.admin, record)
    round_2 = [r for r in rows if r["round"] == 2]
    assert [r["stage"] for r in round_2 if r["state"] == "pending"] == [1]
    assert all(r["kept_from_id"] is None for r in round_2)  # stage 1: nothing kept


async def test_a_marked_answer_read_by_stage_2_keeps_stage_1_as_a_system_action(
    world: World,
) -> None:
    a = world.a
    item = await _item(world, a, [
        {"approvers": [_person(a.tech_a)]},
        {"approvers": [_person(a.tech_b)],
         "condition": {"field": "colour", "op": "in", "value": ["grey", "blue"]}},
    ])  # fmt: skip
    record = await _raised(world, a, item)
    await _approve_all(world, a, record)
    first = next(r for r in await approvals(world, a, a.admin, record) if r["stage"] == 1)
    changed = await _change(world, a, record, answers={"colour": "blue"})
    assert changed.status_code == 200, changed.text
    rows = await approvals(world, a, a.admin, record)
    [kept] = [r for r in rows if r["round"] == 2 and r["stage"] == 1]
    assert (kept["state"], kept["kept_from_id"]) == ("approved", first["id"])  # shown as kept
    assert [r["stage"] for r in rows if r["round"] == 2 and r["state"] == "pending"] == [2]
    history = await world.sql(
        "SELECT source, actor_id FROM field_changes WHERE tenant_id = $1 AND record_id = $2"
        " AND field = 'approval_kept'",
        a.tenant, uuid.UUID(record["id"]),
    )  # fmt: skip
    [line] = history
    assert line["source"] == "system"  # the system kept it ...
    assert line["actor_id"] != str(a.tech_a)  # ... never a new decision by the approver
    assert kept["decided_at"] == first["decided_at"]  # their decision time stays the original


async def test_a_non_material_edit_never_restarts_and_the_charge_is_the_approved_figure(
    world: World,
) -> None:
    a = world.a
    item = await _item(world, a, [{"approvers": [_person(a.tech_a)]}])
    record = await _raised(world, a, item)
    await _approve_all(world, a, record)
    approved = await world.sql(
        "SELECT approved_estimate FROM work_items WHERE tenant_id = $1 AND id = $2",
        a.tenant, uuid.UUID(record["id"]),
    )  # fmt: skip
    assert str(approved[0]["approved_estimate"]) == "500.00"
    # A catalogue price change after approval never touches the approved figure.
    await world.sql(
        "UPDATE catalog_items SET price = 900 WHERE tenant_id = $1 AND id = $2",
        a.tenant, uuid.UUID(item["id"]),
    )  # fmt: skip
    plain = await _change(world, a, record, answers={"note": "Desk 4"})  # unmarked, unpriced
    assert plain.status_code == 200, plain.text
    assert plain.json()["restarted"] == []
    after = await world.sql(
        "SELECT approved_estimate, approval_status FROM work_items WHERE tenant_id = $1"
        " AND id = $2",
        a.tenant, uuid.UUID(record["id"]),
    )  # fmt: skip
    assert (str(after[0]["approved_estimate"]), after[0]["approval_status"]) == (
        "500.00",
        "approved",
    )


async def test_a_quantity_edit_goes_back_and_the_re_approval_moves_the_charge(
    world: World,
) -> None:
    a = world.a
    item = await _item(world, a, [{"approvers": [_person(a.tech_a)]}])
    record = await _raised(world, a, item)
    await _approve_all(world, a, record)
    changed = await _change(world, a, record, quantity=2)
    assert changed.status_code == 200, changed.text
    assert (await fresh(world, a, record))["approval_status"] == "pending"
    before = await world.sql(
        "SELECT approved_estimate, estimated_cost FROM work_items WHERE tenant_id = $1 AND id = $2",
        a.tenant, uuid.UUID(record["id"]),
    )  # fmt: skip
    assert (str(before[0]["approved_estimate"]), str(before[0]["estimated_cost"])) == (
        "500.00", "1000.00",
    )  # fmt: skip  # not approved yet: the charge stays the approved figure
    await _approve_all(world, a, record)
    moved = await world.sql(
        "SELECT approved_estimate FROM work_items WHERE tenant_id = $1 AND id = $2",
        a.tenant, uuid.UUID(record["id"]),
    )  # fmt: skip
    assert str(moved[0]["approved_estimate"]) == "1000.00"


async def test_open_tasks_are_cancelled_and_re_planned_with_new_ids(world: World) -> None:
    a = world.a
    item = await _item(world, a, [{"approvers": [_person(a.tech_a)]}], plan=[step("Set up")])
    record = await _raised(world, a, item)
    await _approve_all(world, a, record)
    tasks = await world.sql(
        "SELECT id, status FROM work_item_tasks WHERE tenant_id = $1 AND work_item_id = $2",
        a.tenant, uuid.UUID(record["id"]),
    )  # fmt: skip
    [old] = [t for t in tasks if t["status"] == "open"]
    assert (await _change(world, a, record, answers={"colour": "blue"})).status_code == 200
    gone = await world.sql(
        "SELECT status FROM work_item_tasks WHERE tenant_id = $1 AND id = $2", a.tenant, old["id"]
    )
    assert gone[0]["status"] == "canceled"
    await _approve_all(world, a, record)
    again = await world.sql(
        "SELECT id FROM work_item_tasks WHERE tenant_id = $1 AND work_item_id = $2"
        " AND status = 'open'",
        a.tenant, uuid.UUID(record["id"]),
    )  # fmt: skip
    assert again
    assert all(t["id"] != old["id"] for t in again)


async def test_once_fulfilment_started_a_material_edit_is_refused(world: World) -> None:
    a = world.a
    item = await _item(world, a, [{"approvers": [_person(a.tech_a)]}], plan=[step("Set up")])
    record = await _raised(world, a, item)
    await _approve_all(world, a, record)
    await world.sql(
        "UPDATE work_item_tasks SET status = 'in_progress' WHERE tenant_id = $1"
        " AND work_item_id = $2",
        a.tenant, uuid.UUID(record["id"]),
    )  # fmt: skip
    refused = await _change(world, a, record, quantity=3)
    assert problem(refused) == (409, "request_in_fulfilment")
    assert (await fresh(world, a, record))["quantity"] in (None, 1)  # nothing saved
    # The coordinator: history explains it (own transaction), keys and reason, never values.
    lines = await world.sql(
        "SELECT new_value, reason, actor_id FROM field_changes WHERE tenant_id = $1"
        " AND record_id = $2 AND field = 'edit_refused'",
        a.tenant, uuid.UUID(record["id"]),
    )  # fmt: skip
    [line] = lines
    assert line["reason"] == "request_in_fulfilment"
    assert json.loads(line["new_value"]) == {"keys": ["quantity"]}
    assert line["actor_id"] == str(a.admin)  # who tried
    seen = await world.call("GET", f"{SR}/{record['id']}/history", a, a.tech_a)
    assert seen.status_code == 200, seen.text
    assert "500.00" not in seen.text  # the estimate's amount never reaches a viewer


async def test_with_no_approval_the_estimate_is_approved_at_submission(world: World) -> None:
    a = world.a
    item = await an_item(world, a, questions=[MODEL, COLOUR], price="500.00", max_quantity=5)
    record = await _raised(world, a, item)
    row = await world.sql(
        "SELECT approved_estimate, approval_status FROM work_items WHERE tenant_id = $1"
        " AND id = $2",
        a.tenant, uuid.UUID(record["id"]),
    )  # fmt: skip
    assert (str(row[0]["approved_estimate"]), row[0]["approval_status"]) == ("500.00", "not_needed")


async def test_kept_from_id_never_points_into_another_tenant(world: World) -> None:
    a, b = world.a, world.b
    item = await _item(world, a, [{"approvers": [_person(a.tech_a)]}])
    record = await _raised(world, a, item)
    [mine] = await approvals(world, a, a.admin, record)
    other = await raise_request(
        world, b, b.requester, catalog_item_id=(await _item(
            world, b, [{"approvers": [_person(b.tech_a)]}]))["id"],
        answers={"model": "air", "colour": "grey"},
    )  # fmt: skip
    [theirs] = await approvals(world, b, b.admin, other.json())
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        with pytest.raises(DBAPIError):  # the composite key: only within the tenant
            await session.execute(
                text("UPDATE work_item_approvals SET kept_from_id = :a WHERE id = :b"),
                {"a": uuid.UUID(mine["id"]), "b": uuid.UUID(theirs["id"])},
            )


async def test_a_requested_for_change_in_fulfilment_is_refused_and_tasks_stay(
    world: World,
) -> None:
    """Lane B's #656 review 1: requested-for is always material; refused in fulfilment."""
    a = world.a
    item = await _item(world, a, [{"approvers": [_person(a.tech_a)]}], plan=[step("Set up")])
    record = await _raised(world, a, item)
    await _approve_all(world, a, record)
    await world.sql(
        "UPDATE work_item_tasks SET status = 'in_progress' WHERE tenant_id = $1"
        " AND work_item_id = $2",
        a.tenant, uuid.UUID(record["id"]),
    )  # fmt: skip
    now = await fresh(world, a, record)
    moved = await world.call(
        "PATCH", f"{SR}/{record['id']}", a, a.admin, json={"on_behalf_of_id": str(a.tech_b)},
        headers={"If-Match": f'"{now["version"]}"', **CONSOLE},
    )  # fmt: skip
    assert problem(moved) == (409, "request_in_fulfilment")
    after = await fresh(world, a, record)
    assert (after["on_behalf_of_id"], after["approval_status"]) == (
        now["on_behalf_of_id"], "approved",
    )  # fmt: skip  # nothing saved, approval untouched
    tasks = await world.sql(
        "SELECT status FROM work_item_tasks WHERE tenant_id = $1 AND work_item_id = $2",
        a.tenant, uuid.UUID(record["id"]),
    )  # fmt: skip
    assert [t["status"] for t in tasks] == ["in_progress"]  # the technicians' work stays
    lines = await world.sql(
        "SELECT new_value, reason FROM field_changes WHERE tenant_id = $1 AND record_id = $2"
        " AND field = 'edit_refused'",
        a.tenant, uuid.UUID(record["id"]),
    )  # fmt: skip
    [line] = lines  # history explains the refusal (its own transaction), never values
    assert line["reason"] == "request_in_fulfilment"
    assert json.loads(line["new_value"]) == {"keys": ["requested_for"]}


async def test_a_half_decided_stage_is_opened_again_in_full_never_kept_half_way(
    world: World,
) -> None:
    """Lane B's #656 review 2: never restart past a stage still waiting."""
    a = world.a
    item = await _item(world, a, [
        {"approvers": [_person(a.tech_a), _person(a.tech_b)], "rule": "all"},
        {"approvers": [_person(a.admin)],
         "condition": {"field": "colour", "op": "in", "value": ["grey", "blue"]}},
    ])  # fmt: skip
    record = await _raised(world, a, item)
    first = next(r for r in await approvals(world, a, a.admin, record)
                 if r["approver_id"] == str(a.tech_a))  # fmt: skip
    assert (await decide(world, a, a.tech_a, record, first, "approve")).status_code == 200
    changed = await _change(world, a, record, answers={"colour": "blue"})  # only stage 2 reads it
    assert changed.status_code == 200, changed.text
    round_2 = [r for r in await approvals(world, a, a.admin, record) if r["round"] == 2]
    assert sorted((r["stage"], r["state"]) for r in round_2) == [(1, "pending"), (1, "pending")]
    assert all(r["kept_from_id"] is None for r in round_2)  # nothing kept half-way


async def test_a_never_opened_earlier_stage_is_simply_evaluated_again(world: World) -> None:
    """Lane B's #656 note: a stage before the restart that never asked anyone (skipped) is never
    kept; the new round evaluates it afresh (still skipped here) and opens the affected stage."""
    a = world.a
    item = await _item(world, a, [
        {"approvers": [_person(a.tech_a)]},
        {"approvers": [_person(a.tech_b)],  # reads only `note`, never set: skipped
         "condition": {"field": "note", "op": "eq", "value": "urgent"}},
        {"approvers": [_person(a.admin)],
         "condition": {"field": "colour", "op": "in", "value": ["grey", "blue"]}},
    ])  # fmt: skip
    record = await _raised(world, a, item)
    await _approve_all(world, a, record)
    stage_2 = [r for r in await approvals(world, a, a.admin, record) if r["stage"] == 2]
    assert [r["state"] for r in stage_2] == ["skipped"]  # nobody was asked
    changed = await _change(world, a, record, answers={"colour": "blue"})  # only stage 3 reads it
    assert changed.status_code == 200, changed.text
    round_2 = [r for r in await approvals(world, a, a.admin, record) if r["round"] == 2]
    shape = sorted((r["stage"], r["state"], r["kept_from_id"] is not None) for r in round_2)
    # Stage 1 kept; stage 2 evaluated again (skipped, never kept); stage 3 asked again.
    assert shape == [(1, "approved", True), (2, "skipped", False), (3, "pending", False)]
