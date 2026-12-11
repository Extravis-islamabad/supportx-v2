"""Changes' tasks, review and closure over HTTP (WP-045d S1; REQ-CHG-088, -090..097).

Real PostgreSQL with RLS. Tasks belong to a stage and hold the move out of it; the review is
written in its own plan sections, never a reason to approve again; closing waits for child
changes and releases; a closed change is locked, every write refused with a labelled code.
"""

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from app.core.errors import AppError, Conflict, NotFound, PermissionDenied
from app.core.tenancy import TenantContext
from app.modules.identity_access import subject_for
from app.modules.work_items.service import change_close
from app.shared.labels import has_label
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_changes_api import CHG, _approve_pending, a_change, move, new_change
from tests.db.test_incidents_api import CONSOLE, Org, World, problem

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world"]  # the fixture, re-used


async def task(world: World, org: Org, item: dict[str, Any], **body: Any) -> httpx.Response:  # noqa: ANN401 - JSON
    return await world.call(
        "POST",
        f"{CHG}/{item['id']}/tasks",
        org,
        org.admin,
        json={"title": "Back up the switch config", **body},
        headers={"Idempotency-Key": str(uuid.uuid4()), **CONSOLE},
    )


async def fresh(world: World, org: Org, item: dict[str, Any]) -> dict[str, Any]:
    return dict((await world.call("GET", f"{CHG}/{item['id']}", org, org.admin)).json())


async def to_planning(world: World, org: Org) -> dict[str, Any]:
    item = await a_change(world, org)
    item = (await move(world, org, item, "submission_awaiting_acceptance")).json()
    return await _approve_pending(world, org, item)


async def closed_change(world: World, org: Org) -> dict[str, Any]:
    """A change closed on the standard path (submission, implementation, review, closure)."""
    made = await world.call(
        "POST",
        CHG,
        org,
        org.admin,
        json={
            "subject": "Patch Tuesday",
            "requester_id": str(org.requester),
            "change_type": "standard",
        },
        headers={"Idempotency-Key": str(uuid.uuid4()), **CONSOLE},
    )
    assert made.status_code == 201, made.text
    item = made.json()
    item = (await move(world, org, item, "implementation_in_progress")).json()
    rows = (await world.call("GET", f"{CHG}/{item['id']}/schedule", org, org.admin)).json()
    row = next(r for r in rows if r["stage"] == "implementation")
    await world.call(
        "PATCH",
        f"{CHG}/{item['id']}/schedule/implementation",
        org,
        org.admin,
        json={"outcome": "successful"},
        headers={"If-Match": f'"{row["version"]}"', **CONSOLE},
    )
    item = await fresh(world, org, item)
    item = (await move(world, org, item, "implementation_implemented")).json()
    codes = (await world.call("GET", f"{CHG}/settings", org, org.admin)).json()["closure_codes"]
    closed = await world.call(
        "POST",
        f"{CHG}/{item['id']}/moves",
        org,
        org.admin,
        json={
            "to_status": "review_complete",
            "closure_code": codes[0]["code"],
            "resolution": "<p>Rolled out to every site.</p>",
        },
        headers={"If-Match": f'"{item["version"]}"', **CONSOLE},
    )
    assert closed.status_code == 200, closed.text
    assert closed.json()["status"] == "closure_closed"
    return dict(closed.json())


async def test_req_chg_088_a_task_belongs_to_the_stage_it_was_made_in(world: World) -> None:
    a = world.a
    item = await to_planning(world, a)
    made = await task(world, a, item)
    assert made.status_code == 201, made.text
    assert made.json()["stage"] == "planning"
    later = await task(world, a, item, title="Check the backout on the lab", stage="cab_review")
    assert later.json()["stage"] == "cab_review"
    wrong = await task(world, a, item, stage="build")  # not on a change's normal path
    assert "invalid_choice" in wrong.text, wrong.text


async def test_req_chg_094_a_stage_is_left_only_with_its_own_tasks_done(world: World) -> None:
    a = world.a
    item = await to_planning(world, a)
    made = (await task(world, a, item)).json()
    await world.call(
        "PUT",
        f"{CHG}/{item['id']}/plan/backout",
        a,
        a.admin,
        json={"content": "<p>Restore the saved configuration</p>"},
        headers={"If-Match": '"0"', **CONSOLE},
    )
    item = await fresh(world, a, item)
    item = (await move(world, a, item, "planning_awaiting_approval")).json()
    # The plan's approval would move the change on to the CAB: the planning task holds it.
    rows = (await world.call("GET", f"{CHG}/{item['id']}/approvals", a, a.admin)).json()
    [entry] = [r for r in rows["items"] if r["state"] == "pending"]
    held = await world.call(
        "POST",
        f"{CHG}/{item['id']}/approvals/{entry['id']}/decision",
        a,
        a.admin,
        json={"decision": "approve"},
        headers={"If-Match": f'"{entry["version"]}"', **CONSOLE},
    )
    # The approval would move the change out of planning: the open task holds it, and says so.
    assert problem(held) == (409, "stage_move_refused"), held.text
    assert held.json()["params"]["reason"] == "stage_tasks_open"
    assert (await fresh(world, a, item))["stage"] == "planning"
    done = await world.call(
        "PATCH",
        f"{CHG}/{item['id']}/tasks/{made['id']}",
        a,
        a.admin,
        json={"status": "done"},
        headers={"If-Match": f'"{made["version"]}"', **CONSOLE},
    )
    assert done.status_code == 200, done.text
    approved = await _approve_pending(world, a, await fresh(world, a, item))
    assert approved["stage"] == "cab_review", approved


async def test_req_chg_096_closing_waits_for_child_changes_and_never_loops(world: World) -> None:
    a = world.a
    parent = await a_change(world, a)
    child = await a_change(world, a)
    url = f"{CHG}/{parent['id']}/children"
    added = await world.call(
        "POST", url, a, a.admin, json={"child_id": child["id"]}, headers=CONSOLE
    )
    assert added.status_code == 201, added.text
    listed = (await world.call("GET", url, a, a.admin)).json()
    assert [c["display_id"] for c in listed] == [child["display_id"]]
    # One parent each, and never a loop.
    other = await a_change(world, a)
    again = await world.call(
        "POST",
        f"{CHG}/{other['id']}/children",
        a,
        a.admin,
        json={"child_id": child["id"]},
        headers=CONSOLE,
    )
    assert "already_linked" in again.text, again.text
    loop = await world.call(
        "POST",
        f"{CHG}/{child['id']}/children",
        a,
        a.admin,
        json={"child_id": parent["id"]},
        headers=CONSOLE,
    )
    assert "change_would_loop" in loop.text, loop.text
    # Canceling the parent is never held up by its children.
    parent = await fresh(world, a, parent)
    canceled = await move(world, a, parent, "closure_canceled", reason_text="Not needed")
    assert canceled.status_code == 200, canceled.text


async def test_req_chg_096_a_closing_move_is_refused_while_a_child_is_open(world: World) -> None:
    a = world.a
    child = await a_change(world, a)
    made = await world.call(
        "POST",
        CHG,
        a,
        a.admin,
        json={"subject": "Parent", "requester_id": str(a.requester), "change_type": "standard"},
        headers={"Idempotency-Key": str(uuid.uuid4()), **CONSOLE},
    )
    parent = made.json()
    added = await world.call(
        "POST",
        f"{CHG}/{parent['id']}/children",
        a,
        a.admin,
        json={"child_id": child["id"]},
        headers=CONSOLE,
    )
    assert added.status_code == 201, added.text
    parent = (
        await move(world, a, await fresh(world, a, parent), "implementation_in_progress")
    ).json()
    rows = (await world.call("GET", f"{CHG}/{parent['id']}/schedule", a, a.admin)).json()
    row = next(r for r in rows if r["stage"] == "implementation")
    await world.call(
        "PATCH",
        f"{CHG}/{parent['id']}/schedule/implementation",
        a,
        a.admin,
        json={"outcome": "successful"},
        headers={"If-Match": f'"{row["version"]}"', **CONSOLE},
    )
    parent = (
        await move(world, a, await fresh(world, a, parent), "implementation_implemented")
    ).json()
    panel = (await world.call("GET", f"{CHG}/{parent['id']}/stages", a, a.admin)).json()
    complete = next(m for m in panel["moves"] if m["to_status"] == "review_complete")
    assert complete["lands_in"] == "closure_closed"
    codes = (await world.call("GET", f"{CHG}/settings", a, a.admin)).json()["closure_codes"]
    refused = await world.call(
        "POST",
        f"{CHG}/{parent['id']}/moves",
        a,
        a.admin,
        json={"to_status": "review_complete", "closure_code": codes[0]["code"]},
        headers={"If-Match": f'"{parent["version"]}"', **CONSOLE},
    )
    assert problem(refused) == (409, "stage_move_refused"), refused.text
    assert refused.json()["params"]["reason"] == "children_open"
    # Once the child is done (canceled here), the parent closes.
    child = await fresh(world, a, child)
    gone = await move(world, a, child, "closure_canceled", reason_text="Folded into the parent")
    assert gone.status_code == 200, gone.text
    closed = await world.call(
        "POST",
        f"{CHG}/{parent['id']}/moves",
        a,
        a.admin,
        json={"to_status": "review_complete", "closure_code": codes[0]["code"]},
        headers={"If-Match": f'"{parent["version"]}"', **CONSOLE},
    )
    assert closed.status_code == 200, closed.text


async def test_req_chg_090_the_review_is_written_without_asking_for_approval_again(
    world: World,
) -> None:
    a = world.a
    item = await to_planning(world, a)
    sections = (await world.call("GET", f"{CHG}/{item['id']}/plan", a, a.admin)).json()
    names = [s["section"] for s in sections]
    assert {"review_findings", "review_went_well", "review_went_badly"} <= set(names)
    wrote = await world.call(
        "PUT",
        f"{CHG}/{item['id']}/plan/review_findings",
        a,
        a.admin,
        json={"content": "<p>No issues.</p>"},
        headers={"If-Match": '"0"', **CONSOLE},
    )
    assert wrote.status_code == 200, wrote.text
    since = (
        await world.call("GET", f"{CHG}/{item['id']}/approvals/changes-since", a, a.admin)
    ).json()
    assert all(not s["changes"] for s in since), since  # the review is never "changed since"


async def test_req_chg_091_the_review_date_is_kept_with_the_change(world: World) -> None:
    a = world.a
    item = await a_change(world, a)
    due = (datetime.now(UTC) + timedelta(days=14)).replace(microsecond=0)
    current = (await world.call("GET", f"{CHG}/{item['id']}/details", a, a.admin)).json()
    saved = await world.call(
        "PATCH",
        f"{CHG}/{item['id']}/details",
        a,
        a.admin,
        json={"review_due_at": due.isoformat()},
        headers={"If-Match": f'"{current["version"]}"', **CONSOLE},
    )
    assert saved.status_code == 200, saved.text
    assert datetime.fromisoformat(saved.json()["review_due_at"]) == due


async def test_req_chg_097_a_closed_change_is_locked_with_a_labelled_code(world: World) -> None:
    """The coordinator: every write refused with `record_closed`, never a raw error."""
    a = world.a
    item = await closed_change(world, a)
    assert item["resolution"] == "<p>Rolled out to every site.</p>"  # REQ-CHG-095's description
    version = {"If-Match": f'"{item["version"]}"', **CONSOLE}
    writes = [
        ("PATCH", f"{CHG}/{item['id']}", {"subject": "Changed"}, version),
        ("PATCH", f"{CHG}/{item['id']}/details", {"change_reason": None}, version),
        (
            "PUT",
            f"{CHG}/{item['id']}/plan/impact",
            {"content": "<p>x</p>"},
            {"If-Match": '"0"', **CONSOLE},
        ),
        (
            "POST",
            f"{CHG}/{item['id']}/tasks",
            {"title": "Late task"},
            {"Idempotency-Key": str(uuid.uuid4()), **CONSOLE},
        ),
        (
            "POST",
            f"{CHG}/{item['id']}/downtimes",
            {
                "starts_at": "2027-05-01T00:00:00Z",
                "ends_at": "2027-05-01T01:00:00Z",
            },
            {"Idempotency-Key": str(uuid.uuid4()), **CONSOLE},
        ),
    ]
    other = await a_change(world, a)
    writes += [
        # Lane B's review of #378: children and the freeze override are locked too.
        ("POST", f"{CHG}/{item['id']}/children", {"child_id": other["id"]}, CONSOLE),
        (
            "POST",
            f"{CHG}/{item['id']}/freeze-override",
            {"reason": "Too late", "window_ids": [str(uuid.uuid4())]},
            version,
        ),
    ]
    for method, url, body, headers in writes:
        refused = await world.call(method, url, a, a.admin, json=body, headers=headers)
        assert refused.status_code == 409, (method, url, refused.status_code, refused.text)
        assert refused.json().get("code") == "record_closed", (method, url, refused.text)
    schedule = (await world.call("GET", f"{CHG}/{item['id']}/schedule", a, a.admin)).json()
    row = next(r for r in schedule if r["stage"] == "implementation")
    late = await world.call(
        "PATCH",
        f"{CHG}/{item['id']}/schedule/implementation",
        a,
        a.admin,
        json={"scheduled_start": "2027-05-01T00:00:00Z", "scheduled_end": "2027-05-01T01:00:00Z"},
        headers={"If-Match": f'"{row["version"]}"', **CONSOLE},
    )
    assert problem(late) == (409, "record_closed"), late.text


async def _bulk(
    world: World,
    org: Org,
    action: str,
    records: list[dict[str, Any]],
    *,
    user: uuid.UUID | None = None,
    **changes: str,
) -> dict[str, Any]:
    from app.modules.work_items.service.bulk import run_bulk_jobs  # noqa: PLC0415 - the runner

    started = await world.call(
        "POST",
        f"{CHG}/bulk",
        org,
        user or org.admin,
        json={"action": action, "changes": changes, "record_ids": [r["id"] for r in records]},
    )
    assert started.status_code == 202, started.text
    await run_bulk_jobs(world.app.state.db, world.app.state.settings)
    done = await world.call(
        "GET", f"{CHG}/bulk-jobs/{started.json()['id']}", org, user or org.admin
    )
    assert done.status_code == 200, done.text
    return dict(done.json())


async def _in_review(world: World, org: Org) -> dict[str, Any]:
    made = await world.call(
        "POST",
        CHG,
        org,
        org.admin,
        json={"subject": "Bulk", "requester_id": str(org.requester), "change_type": "standard"},
        headers={"Idempotency-Key": str(uuid.uuid4()), **CONSOLE},
    )
    item = made.json()
    item = (await move(world, org, item, "implementation_in_progress")).json()
    rows = (await world.call("GET", f"{CHG}/{item['id']}/schedule", org, org.admin)).json()
    row = next(r for r in rows if r["stage"] == "implementation")
    await world.call(
        "PATCH",
        f"{CHG}/{item['id']}/schedule/implementation",
        org,
        org.admin,
        json={"outcome": "successful"},
        headers={"If-Match": f'"{row["version"]}"', **CONSOLE},
    )
    return dict(
        (await move(world, org, await fresh(world, org, item), "implementation_implemented")).json()
    )


async def test_req_chg_101_bulk_close_closes_what_may_close_and_says_why_the_rest_did_not(
    world: World,
) -> None:
    """AC1: of three changes in review, the one with an open child is skipped, with why; a change
    still in submission has no move to closed and is skipped too. Nothing leaves its life cycle.
    """
    a = world.a
    ready = [await _in_review(world, a), await _in_review(world, a)]
    held = await _in_review(world, a)
    child = await a_change(world, a)
    added = await world.call(
        "POST",
        f"{CHG}/{held['id']}/children",
        a,
        a.admin,
        json={"child_id": child["id"]},
        headers=CONSOLE,
    )
    assert added.status_code == 201, added.text
    early = await a_change(world, a)
    codes = (await world.call("GET", f"{CHG}/settings", a, a.admin)).json()["closure_codes"]
    job = await _bulk(world, a, "close", [*ready, held, early], closure_code=codes[0]["code"])
    outcomes = {r["id"]: (r["outcome"], r["code"]) for r in job["results"]}
    for r in ready:
        assert outcomes[r["id"]][0] == "done", outcomes
        assert (await fresh(world, a, r))["status"] == "closure_closed"
    assert outcomes[held["id"]][0] == "skipped", outcomes
    assert outcomes[early["id"]] == ("skipped", "not_closable_from_here"), outcomes
    assert (await fresh(world, a, held))["stage"] == "review"
    assert (await fresh(world, a, early))["stage"] == "submission"


async def _listed(world: World, org: Org, view: str) -> set[str]:
    page = await world.call("GET", CHG, org, org.admin, params={"view": view})
    assert page.status_code == 200, page.text
    return {i["id"] for i in page.json()["items"]}


async def test_req_chg_098_the_change_list_has_its_own_views(world: World) -> None:
    """In implementation now, emergency changes and due for review list exactly theirs; the CAB's
    own view is offered too, and those with no filter equivalent say so for export.
    """
    a = world.a
    planned = await a_change(world, a)
    standard = await new_change(world, a, a.admin, change_type="standard")
    assert standard.status_code == 201, standard.text
    moved = await move(world, a, standard.json(), "implementation_in_progress")
    assert moved.status_code == 200, moved.text
    implementing = moved.json()
    made = await new_change(world, a, a.admin, change_type="emergency")
    assert made.status_code == 201, made.text
    emergency = made.json()
    reviewing = await _in_review(world, a)
    later = await _in_review(world, a)
    for item, days in ((reviewing, -1), (later, 7)):
        current = (await world.call("GET", f"{CHG}/{item['id']}/details", a, a.admin)).json()
        due = (datetime.now(UTC) + timedelta(days=days)).replace(microsecond=0)
        saved = await world.call(
            "PATCH",
            f"{CHG}/{item['id']}/details",
            a,
            a.admin,
            json={"review_due_at": due.isoformat()},
            headers={"If-Match": f'"{current["version"]}"', **CONSOLE},
        )
        assert saved.status_code == 200, saved.text
    views = [v["view"] for v in (await world.call("GET", f"{CHG}/views", a, a.admin)).json()]
    for code in ("awaiting_cab", "in_implementation", "emergency", "due_for_review"):
        assert code in views, views
    now_implementing = await _listed(world, a, "in_implementation")
    assert implementing["id"] in now_implementing
    assert planned["id"] not in now_implementing
    emergencies = await _listed(world, a, "emergency")
    assert emergency["id"] in emergencies
    assert planned["id"] not in emergencies
    due_now = await _listed(world, a, "due_for_review")
    assert reviewing["id"] in due_now
    assert later["id"] not in due_now
    assert planned["id"] not in await _listed(world, a, "awaiting_cab")
    filters = {
        f["view"]: f for f in (await world.call("GET", f"{CHG}/view-filters", a, a.admin)).json()
    }
    assert filters["awaiting_cab"]["expressible"] is True
    assert filters["in_implementation"]["expressible"] is False


async def test_req_chg_101_bulk_assign_and_take_follow_the_group_rule(world: World) -> None:
    """Assign sets the group and owner where the owner is in it, and skips the rest with why
    (D-154a); take makes the technician the owner of each change they may take.
    """
    a = world.a
    first, second, third = [await a_change(world, a) for _ in range(3)]
    job = await _bulk(
        world, a, "assign", [first, second], group_id=str(a.ga), technician_id=str(a.tech_a)
    )
    assert job["done_count"] == 2, job
    for item in (first, second):
        now = await fresh(world, a, item)
        assert (now["group_id"], now["technician_id"]) == (str(a.ga), str(a.tech_a))
    outside = await _bulk(
        world, a, "assign", [third], group_id=str(a.ga), technician_id=str(a.tech_b)
    )
    result = outside["results"][0]
    assert (result["outcome"], result["code"]) == ("skipped", "technician_not_in_group"), result
    assert (await fresh(world, a, third))["technician_id"] is None
    taken = await _bulk(world, a, "take", [third], user=a.tech_a)
    assert taken["done_count"] == 1, taken
    assert (await fresh(world, a, third))["technician_id"] == str(a.tech_a)


async def test_req_chg_101_bulk_cancel_with_a_reason_and_bulk_delete(world: World) -> None:
    """WP-046a S1 PR 2: cancel takes each change's own listed cancel move with the reason;
    one past the point a cancel is offered is skipped and says why; delete moves to the trash.
    """
    a = world.a
    first, second, gone = [await a_change(world, a) for _ in range(3)]
    without = await world.call(
        "POST",
        f"{CHG}/bulk",
        a,
        a.admin,
        json={"action": "cancel", "changes": {}, "record_ids": [first["id"]]},
        headers={"Idempotency-Key": str(uuid.uuid4()), **CONSOLE},
    )
    assert without.status_code == 422, without.text  # a cancel says why
    job = await _bulk(world, a, "cancel", [first, second], reason_text="Superseded by CHG-9")
    assert job["done_count"] == 2, job
    for item in (first, second):
        now = await fresh(world, a, item)
        assert (now["status"], now["status_category"]) == ("closure_canceled", "canceled")
    again = await _bulk(world, a, "cancel", [first], reason_text="Twice")
    assert again["results"][0]["outcome"] == "skipped", again
    removed = await _bulk(world, a, "delete", [gone])
    assert removed["done_count"] == 1, removed
    shown = await world.call("GET", f"{CHG}/{gone['id']}", a, a.admin)
    assert shown.status_code == 404, shown.text
    # Incidents cancel through their own life cycle, never this action (moving to the trash is
    # every type's since QA P2-08: tests/db/test_incident_bulk_trash.py).
    refused = await world.call(
        "POST",
        "/incidents/bulk",
        a,
        a.admin,
        json={
            "action": "cancel",
            "changes": {"reason_text": "x"},
            "record_ids": [str(uuid.uuid4())],
        },
        headers={"Idempotency-Key": str(uuid.uuid4()), **CONSOLE},
    )
    assert refused.status_code == 422, refused.text


# --- close_change: one change's close for other flows (lane C's REQ-REL-052) ---------------------


async def _close(
    world: World,
    org: Org,
    user: uuid.UUID,
    item: dict[str, Any],
    without: frozenset[str] = frozenset(),
    **values: Any,  # noqa: ANN401 - the call's keywords
) -> Any:  # noqa: ANN401 - the view or the refusal
    """close_change as a closing release calls it: one savepoint per change, refusals returned."""
    async with world.app.state.db.tenant_session(
        TenantContext(org.tenant, user_id=user)
    ) as session:
        subject = await subject_for(session, org.tenant, user)
        if without:  # the same person, short of these rights (a view-only role, in effect)
            grants = {k: v for k, v in subject.grants.items() if k not in without}
            subject = replace(subject, grants=grants, is_tenant_admin=False)
        try:
            async with session.begin_nested():
                return await change_close.close_change(
                    session,
                    subject,
                    uuid.UUID(item["id"]),
                    expected_version=values.pop("version", item["version"]),
                    source="api",
                    **values,
                )
        except AppError as refused:
            return refused


async def test_close_change_closes_by_the_change_s_own_close_and_raises_its_refusals(
    world: World,
) -> None:
    a = world.a
    codes = (await world.call("GET", f"{CHG}/settings", a, a.admin)).json()["closure_codes"]
    code = codes[0]["code"]
    ready = await _in_review(world, a)
    # The closing rules: the code is asked for, as on the change screen.
    missing = await _close(world, a, a.admin, ready, closure_code=None)
    assert isinstance(missing, AppError)
    assert (await fresh(world, a, ready))["stage"] == "review"
    stale = await _close(world, a, a.admin, ready, closure_code=code, version=ready["version"] - 1)
    assert isinstance(stale, Conflict)
    closed = await _close(world, a, a.admin, ready, closure_code=code)
    assert not isinstance(closed, AppError), closed
    after = await fresh(world, a, ready)
    assert (after["status"], after["closure_code"]) == ("closure_closed", code)
    # History records it as any close (one saved change, by the person).
    assert "status" in {
        c["field"]
        for e in (await world.call("GET", f"{CHG}/{ready['id']}/history", a, a.admin)).json()[
            "items"
        ]
        for c in e["changes"]
    }
    # Not at its review: no close is listed from here.
    early = await a_change(world, a)
    refused = await _close(world, a, a.admin, early, closure_code=code)
    assert isinstance(refused, Conflict)
    assert (refused.instance_code, refused.params) == (
        "not_closable_from_here",
        {"status": early["status"]},
    )
    # Someone who cannot see the change hears nothing about it.
    hidden = await _close(world, a, a.requester, await _in_review(world, a), closure_code=code)
    assert isinstance(hidden, NotFound)


async def test_close_change_a_listed_close_you_may_not_run_says_why(world: World) -> None:
    """Lane C's #429 review: the skip bulk close and a closing release show most. The close is
    listed (the change is at its review), but this person may not run it: the code, and a
    reason that has its own label."""
    a = world.a
    codes = (await world.call("GET", f"{CHG}/settings", a, a.admin)).json()["closure_codes"]
    ready = await _in_review(world, a)
    # The admin sees the change; without changes.edit the close is listed but not theirs to run.
    refused = await _close(
        world, a, a.admin, ready, without=frozenset({"changes.edit"}), closure_code=codes[0]["code"]
    )
    assert isinstance(refused, PermissionDenied), refused
    assert refused.instance_code == "transition_not_allowed"
    reason = refused.params["reason"]
    assert isinstance(reason, str)
    assert has_label(f"action_reason.{reason}"), reason
    assert (await fresh(world, a, ready))["stage"] == "review"  # nothing moved
