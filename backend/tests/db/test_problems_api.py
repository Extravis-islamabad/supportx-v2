"""Problems on the work-item engine (WP-044a s1; unproven REQ-PRB-001..003, -009, -023). Real
Postgres.

A problem is a work item of its own type: PRB display IDs from its own counter, the Appendix A
life cycle (on hold resumes where it was put on hold), the engine's permissions under
`problems.*` (technicians see every problem, create them and work their groups' ones), and
tenant isolation. Requesters never reach a problem.
"""

import uuid
from typing import Any

from app.modules.work_items.service.bulk import run_bulk_jobs
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import CONSOLE, Org, World, field_codes, problem, role

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world"]  # the fixture, re-used

PRB = "/problems"


async def new_problem(world: World, org: Org, user: uuid.UUID, **values: Any) -> Any:  # noqa: ANN401
    body = {"subject": "Mail keeps timing out", "requester_id": str(user), **values}
    return await world.call("POST", PRB, org, user, json=body, headers=CONSOLE)


async def write_root_cause(world: World, org: Org, user: uuid.UUID, record: dict[str, Any]) -> None:
    """Fill the root cause (needed before the cause is confirmed, WP-044b)."""
    current = (await world.call("GET", f"{PRB}/{record['id']}", org, user)).json()
    done = await world.call(
        "PATCH",
        f"{PRB}/{record['id']}",
        org,
        user,
        json={"root_cause": "<p>The relay certificate expired.</p>"},
        headers={"If-Match": f'"{current["version"]}"', **CONSOLE},
    )
    assert done.status_code == 200, done.text


async def act(
    world: World,
    org: Org,
    user: uuid.UUID,
    record: dict[str, Any],
    action: str,
    **body: Any,  # noqa: ANN401 - JSON
) -> Any:  # noqa: ANN401 - an httpx response
    return await world.call(
        "POST",
        f"{PRB}/{record['id']}/actions/{action}",
        org,
        user,
        headers={"If-Match": f'"{record["version"]}"', **CONSOLE},
        json=body or None,
    )


# unproven REQ-PRB-001: No shared engine contract suite run for the problem type (AC1); private-note
#   exclusion from notifications/linked incident views untested (AC2); problem trash/restore
#   untested (AC3); no systematic console-action vs API permission parity check (AC4).
# partial REQ-PRB-003: covers criteria 1; missing: AC2 (prefix change to PBM, old PRB-1 still opens)
#   and AC3 (next number below highest used refused) not asserted for problems (also:
#   test_problem_lifecycle.py:: test_problems_are_a_registered_type)
async def test_a_problem_has_its_own_ids_and_stays_in_its_tenant(world: World) -> None:
    a, b = world.a, world.b
    first = await new_problem(world, a, a.tech_a, group_id=str(a.ga))
    assert first.status_code == 201, first.text
    second = await new_problem(world, a, a.tech_a, group_id=str(a.ga))
    made = first.json()
    assert (made["display_id"], second.json()["display_id"]) == ("PRB-1", "PRB-2")
    assert made["type"] == "problem"
    assert made["status"] == "assigned"  # its creator owns it (QA6-PRB-03)
    incident = await world.create(a, a.admin)
    assert incident["display_id"].startswith("INC-")  # its own counter
    other = await world.call("GET", f"{PRB}/{made['id']}", b, b.admin)
    assert problem(other)[0] == 404  # RLS
    listed = await world.call("GET", PRB, b, b.admin)
    assert made["id"] not in {r["id"] for r in listed.json()["items"]}
    as_incident = await world.call("GET", f"/incidents/{made['id']}", a, a.admin)
    assert problem(as_incident)[0] == 404  # a problem is never read as an incident


# partial REQ-PRB-023: covers criteria 1, 2; missing: AC1 and AC2 proven. AC3: on_hold is asserted
#   to be in the paused category, but the target-date countdown pausing is never asserted. (also:
#   test_problem_lifecycle.py:: test_the_appendix_transitions; test_problem_lifecycle.py::
#   test_the_appendix_statuses_and_categories)
# partial REQ-PRB-024: covers criteria 2; missing: AC2 only as server refusal naming root_cause
#   alone (missing == [root_cause]) and a UI message naming it; no prompt dialog asserted. AC1
#   (status refused on edit/PATCH) and AC3 (closed time set only by close, direct write refused) not
#   asserted for problems (also: problems.test.tsx:: QA10-P1-04: a move refused for an empty field
#   names the fiel)
async def test_the_life_cycle_and_on_hold_resuming_where_it_was(world: World) -> None:
    a = world.a
    record = (await new_problem(world, a, a.tech_a, group_id=str(a.ga))).json()

    async def move(action: str, **body: Any) -> dict[str, Any]:  # noqa: ANN401 - JSON
        nonlocal record
        done = await act(world, a, a.tech_a, record, action, **body)
        assert done.status_code == 200, done.text
        record = dict(done.json())
        return record

    assert (await move("investigate"))["status"] == "investigating"
    refused = await act(world, a, a.tech_a, record, "hold")
    assert problem(refused)[0] == 422  # putting on hold asks for a reason
    assert (await move("hold", reason_code="more_information"))["status"] == "on_hold"
    assert record["status_category"] == "paused"
    assert (await move("resume"))["status"] == "investigating"
    # The cause is confirmed only with a root cause written (WP-044b).
    unwritten = await act(world, a, a.tech_a, record, "confirm_root_cause")
    assert problem(unwritten)[0] == 422
    assert {e["field"]: e["code"] for e in unwritten.json()["errors"]} == {
        "body.root_cause": "required_to_confirm_cause"
    }
    confirm = {o["action"]: o for o in record["actions"]}["confirm_root_cause"]
    assert confirm["missing"] == ["root_cause"]
    await write_root_cause(world, a, a.tech_a, record)
    record = (await world.call("GET", f"{PRB}/{record['id']}", a, a.tech_a)).json()
    assert (await move("confirm_root_cause"))["status"] == "root_cause_found"
    assert (await move("await_fix"))["status"] == "awaiting_fix"
    assert (await move("hold", reason_code="more_information"))["status"] == "on_hold"
    assert (await move("resume"))["status"] == "awaiting_fix"  # where it was, not a default
    not_here = await act(world, a, a.tech_a, record, "confirm_root_cause")
    assert problem(not_here) == (409, "invalid_transition")
    assert (await move("investigate"))["status"] == "investigating"  # the fix failed


async def test_who_may_do_what_with_problems(world: World) -> None:
    a = world.a
    mine = (await new_problem(world, a, a.admin, group_id=str(a.ga))).json()
    theirs = (await new_problem(world, a, a.admin, group_id=str(a.gb))).json()
    # Technicians see every problem (problems.view all) and create them.
    seen = await world.call("GET", PRB, a, a.tech_a)
    assert {mine["id"], theirs["id"]} <= {r["id"] for r in seen.json()["items"]}
    assert (await new_problem(world, a, a.tech_a)).status_code == 201
    # They work their groups' problems only (what "manage at group" gave them).
    assert (await act(world, a, a.tech_a, mine, "investigate")).status_code == 200
    refused = await act(world, a, a.tech_a, theirs, "investigate")
    assert problem(refused)[0] == 403
    # Delete stays with the admins.
    gone = await world.call(
        "DELETE",
        f"{PRB}/{theirs['id']}",
        a,
        a.tech_b,
        headers={"If-Match": f'"{theirs["version"]}"', **CONSOLE},
    )
    assert problem(gone)[0] == 403
    # Requesters never reach a problem.
    assert problem(await world.call("GET", PRB, a, a.requester))[0] == 403
    assert (await new_problem(world, a, a.requester)).status_code == 403


async def test_a_role_with_the_mapped_grants_works_group_problems(world: World) -> None:
    """Lane B's check: what 0077 gives a role saved with problems.manage(group) still works."""
    a = world.a
    lead = await role(
        world,
        a,
        "Problem lead",
        [
            ("problems.view", "all"),
            ("problems.create", "all"),
            ("problems.edit", "group"),
            ("problems.assign", "group"),
            ("problems.close", "group"),
        ],
    )
    granted = await world.call("PUT", f"/users/{a.requester2}/roles/{lead}", a, a.admin)
    assert granted.status_code in {200, 204}, granted.text
    await world.call("PUT", f"/organization/groups/{a.ga}/members/{a.requester2}", a, a.admin)
    record = (await new_problem(world, a, a.admin, group_id=str(a.ga))).json()
    changed = await world.call(
        "PATCH",
        f"{PRB}/{record['id']}",
        a,
        a.requester2,
        json={"subject": "Mail times out every morning"},
        headers={"If-Match": f'"{record["version"]}"', **CONSOLE},
    )
    assert changed.status_code == 200, changed.text


# unproven REQ-PRB-008: Only checks the fallback policy rows (P2 = 10 business days) and that a
#   target date exists; the computed date (10 business days in operating hours) is not asserted
#   (AC1). Paused countdown + history (AC2), missed-target notification to owner and group head
#   (AC3), and manual target with actor/reason not overwritten (AC4) untested.
async def test_a_problem_gets_a_target_date_and_no_first_response(world: World) -> None:
    """unproven REQ-PRB-008, Appendix A: business days by priority; response SLAs are off for
    problems."""
    a = world.a
    made = await new_problem(
        world, a, a.admin, group_id=str(a.ga), impact="organisation", urgency="high"
    )
    assert made.status_code == 201, made.text
    record = made.json()
    assert record["resolution_due_at"] is not None  # the target date
    assert record["first_response_due_at"] is None
    targets = await world.sql(
        "SELECT t.kind, t.priority, t.amount, t.unit FROM sla_policy_targets t"
        " JOIN sla_policies p ON p.id = t.policy_id"
        " WHERE p.tenant_id = $1 AND p.record_type = 'problem' AND p.fallback ORDER BY t.priority",
        a.tenant,
    )
    assert [(r["kind"], r["priority"], r["amount"], r["unit"]) for r in targets] == [
        ("resolution", "p1", 5, "business_days"),
        ("resolution", "p2", 10, "business_days"),
        ("resolution", "p3", 20, "business_days"),
        ("resolution", "p4", 40, "business_days"),
    ]


# partial REQ-PRB-005: covers criteria 1; missing: AC1 proven (before_start field error). AC2:
#   root_cause_category is only listed as a report dimension; no report run grouping closed problems
#   by it. AC3: disabling a category hiding it for new problems while kept on old ones not asserted.
#   (also: test_problem_reports.py:: test_d15_the_problem_source_offers_its_own_figures)
async def test_a_problems_own_fields(world: World) -> None:
    """partial REQ-PRB-005, -006: type and root cause from the tenant's lists; the outage window."""
    a = world.a
    made = await new_problem(
        world,
        a,
        a.admin,
        problem_type="proactive",
        root_cause_category="capacity_or_performance",
        outage_started_at="2026-11-04T08:00:00+05:00",
        outage_ended_at="2026-11-04T09:30:00+05:00",
    )
    assert made.status_code == 201, made.text
    record = made.json()
    assert (record["problem_type"], record["root_cause_category"]) == (
        "proactive",
        "capacity_or_performance",
    )
    wrong = await new_problem(world, a, a.admin, problem_type="sideways")
    assert {e["field"]: e["code"] for e in wrong.json()["errors"]} == {
        "body.problem_type": "invalid_choice"
    }
    backwards = await world.call(
        "PATCH",
        f"{PRB}/{record['id']}",
        a,
        a.admin,
        json={"outage_ended_at": "2026-11-04T07:00:00+05:00"},
        headers={"If-Match": f'"{record["version"]}"', **CONSOLE},
    )
    assert {e["field"]: e["code"] for e in backwards.json()["errors"]} == {
        "body.outage_ended_at": "before_start"
    }
    history = await world.sql(
        "SELECT field FROM field_changes WHERE tenant_id = $1 AND record_id = $2",
        a.tenant,
        uuid.UUID(record["id"]),
    )
    assert {"problem_type", "root_cause_category"} <= {r["field"] for r in history}
    # Never on an incident.
    on_incident = await world.call(
        "POST",
        "/incidents",
        a,
        a.admin,
        json={"subject": "x", "requester_id": str(a.requester), "problem_type": "reactive"},
        headers=CONSOLE,
    )
    assert {e["field"]: e["code"] for e in on_incident.json()["errors"]} == {
        "body.problem_type": "not_allowed"
    }


# --- from incidents, similar and copy (WP-044a s3; partial REQ-PRB-011, -012, -014, -015) ---------


async def causes(world: World, org: Org, incident: dict[str, Any]) -> list[str]:
    """The display IDs of the problems an incident is caused by (at most one)."""
    rows = await world.sql(
        "SELECT w.display_id FROM work_item_links l JOIN work_items w ON w.id = l.target_id"
        " WHERE l.tenant_id = $1 AND l.source_id = $2 AND l.kind = 'caused_by'"
        " AND l.deleted_at IS NULL",
        org.tenant,
        uuid.UUID(incident["id"]),
    )
    return [r["display_id"] for r in rows]


# partial REQ-PRB-011: covers criteria 1, 2; missing: AC1 subject prefill proven (API, UI, e2e) but
#   category prefill never asserted. AC2 proven (caused_by on both, link history on both). AC3
#   (attachments offered, not copied unless chosen) untested. (also: problems.test.tsx:: creates one
#   from an incident: prefilled, similar problems sh; problems.spec.ts:: a problem from an incident:
#   prefilled, a similar one shown, )
async def test_a_problem_from_one_incident_is_prefilled_and_linked(world: World) -> None:
    """partial REQ-PRB-011 AC1, AC2: the incident's values, then caused by on both, with history."""
    a = world.a
    incident = await world.create(
        a, a.admin, group_id=str(a.ga), impact="organisation", urgency="high"
    )
    filled = await world.call(
        "GET", f"{PRB}/prefill?incident_id={incident['id']}", a, a.tech_a, headers=CONSOLE
    )
    assert filled.status_code == 200, filled.text
    values = filled.json()
    assert (values["subject"], values["impact"], values["urgency"]) == (
        "Mail is down",
        "organisation",
        "high",
    )
    assert values["requester_id"] == str(a.tech_a)  # reported by: the creator
    made = await world.call(
        "POST",
        f"{PRB}/from-incidents",
        a,
        a.tech_a,
        json={
            "problem": {
                "subject": values["subject"],
                "requester_id": values["requester_id"],
                "group_id": str(a.ga),
            },
            "main_incident_id": incident["id"],
        },
        headers=CONSOLE,
    )
    assert made.status_code == 201, made.text
    created = made.json()
    assert created["bulk_jobs"] == []
    prb = created["problem"]
    assert await causes(world, a, incident) == [prb["display_id"]]
    on_incident = await world.call("GET", f"/incidents/{incident['id']}/links", a, a.tech_a)
    assert [
        (link["relation"], link["other_type"], link["other_display_id"])
        for link in on_incident.json()
    ] == [("caused_by", "problem", prb["display_id"])]
    on_problem = await world.call("GET", f"{PRB}/{prb['id']}/links", a, a.tech_a)
    assert [(link["relation"], link["other_type"]) for link in on_problem.json()] == [
        ("causes", "incident")
    ]
    history = await world.sql(
        "SELECT record_id FROM field_changes WHERE tenant_id = $1 AND field = 'link'",
        a.tenant,
    )
    assert {str(r["record_id"]) for r in history} >= {incident["id"], prb["id"]}
    # The requester of an incident never reaches the problem through its links.
    assert (
        problem(
            await world.call("GET", f"{PRB}/prefill?incident_id={incident['id']}", a, a.requester)
        )[0]
        == 403
    )


# partial REQ-PRB-012: covers criteria 1, 2; missing: AC1/AC2 proven (all linked by job;
#   already-caused listed and moved only when confirmed). AC3: new problem's history listing every
#   incident linked at creation not asserted. AC4: >1000 refused only checked as a bare 422, the
#   limit explanation (code/params) not asserted. (also: problems.test.tsx:: QA10-P1-02: from one
#   incident another problem causes, the mo)
async def test_one_problem_from_many_incidents_moves_only_what_was_confirmed(
    world: World,
) -> None:
    """partial REQ-PRB-012 AC1, AC2: the others link by job; one already caused stays unless
    moved."""
    a = world.a
    main, plain, kept, moved = [
        await world.create(a, a.admin, group_id=str(a.ga)) for _ in range(4)
    ]
    older = (await new_problem(world, a, a.admin, group_id=str(a.ga))).json()
    for incident in (kept, moved):
        linked = await world.call(
            "POST",
            f"{PRB}/{older['id']}/incidents",
            a,
            a.tech_a,
            json={"incident_id": incident["id"]},
        )
        assert linked.json() == {"linked": True}, linked.text
    ids = [main["id"], plain["id"], kept["id"], moved["id"]]
    preview = await world.call(
        "POST", f"{PRB}/from-incidents/preview", a, a.tech_a, json={"incident_ids": ids}
    )
    assert preview.json()["already_caused"] == [
        {"incident_id": kept["id"], "problem_display_id": older["display_id"]},
        {"incident_id": moved["id"], "problem_display_id": older["display_id"]},
    ]
    made = await world.call(
        "POST",
        f"{PRB}/from-incidents",
        a,
        a.tech_a,
        json={
            "problem": {
                "subject": "Mail outages",
                "requester_id": str(a.tech_a),
                "group_id": str(a.ga),
            },
            "main_incident_id": main["id"],
            "incident_ids": ids,
            "move_incident_ids": [moved["id"]],
        },
        headers=CONSOLE,
    )
    assert made.status_code == 201, made.text
    assert len(made.json()["bulk_jobs"]) == 2  # one to link, one to move
    await run_bulk_jobs(world.app.state.db, world.app.state.settings)
    new = made.json()["problem"]["display_id"]
    assert [await causes(world, a, i) for i in (main, plain, kept, moved)] == [
        [new],
        [new],
        [older["display_id"]],  # left where it was: not confirmed
        [new],
    ]
    again = await world.call(
        "POST", f"{PRB}/{older['id']}/incidents", a, a.tech_a, json={"incident_id": main["id"]}
    )
    assert problem(again) == (409, "incident_has_problem")
    assert again.json()["params"] == {"display_id": new}
    too_many = await world.call(
        "POST",
        f"{PRB}/from-incidents/preview",
        a,
        a.tech_a,
        json={"incident_ids": [str(uuid.uuid4()) for _ in range(1001)]},
    )
    assert too_many.status_code == 422  # AC4


# partial REQ-PRB-014: covers criteria 1; missing: AC1 essentially proven (similar listed, e2e shows
#   it while the form is open; 1 s bound not measured). AC2 'link to this problem instead' (links
#   incidents, no new problem) untested. AC3 only checked across tenants, not a same-tenant problem
#   the user may not see; known errors in the list untested. (also: problems.spec.ts:: a problem
#   from an incident: prefilled, a similar one shown, ; problems.test.tsx:: creates one from an
#   incident: prefilled, similar problems sh)
async def test_similar_problems_only_open_and_visible(world: World) -> None:
    """partial REQ-PRB-014 AC1, AC3."""
    a, b = world.a, world.b
    await new_problem(world, a, a.admin, subject="Printer queue stalls on floor three")
    await new_problem(world, b, b.admin, subject="Printer queue stalls on floor three")
    found = await world.call("GET", f"{PRB}/similar?q=printer queue stalls", a, a.tech_a)
    assert found.status_code == 200, found.text
    assert [r["subject"] for r in found.json()] == ["Printer queue stalls on floor three"]
    assert (await world.call("GET", f"{PRB}/similar?q=pr", a, a.tech_a)).json() == []


# partial REQ-PRB-015: covers criteria 2, 3; missing: AC2 and AC3 proven (marked title, copied_from
#   history; retired category listed and left empty). AC1 choosing parts (fields + analysis, no
#   tasks/attachments) not tested: copy takes no part selection and tasks/attachments absence is not
#   asserted.
async def test_a_copy_has_the_fields_a_marked_title_and_names_the_original(world: World) -> None:
    """partial REQ-PRB-015 AC1..AC3."""
    a = world.a
    original = (
        await new_problem(
            world,
            a,
            a.admin,
            group_id=str(a.ga),
            problem_type="proactive",
            root_cause_category="capacity_or_performance",
        )
    ).json()
    await world.sql(
        "UPDATE work_item_reasons SET disabled_at = now()"
        " WHERE tenant_id = $1 AND type = 'problem' AND list = 'root_cause'"
        " AND code = 'capacity_or_performance'",
        a.tenant,
    )
    preview = await world.call("GET", f"{PRB}/{original['id']}/copy", a, a.tech_a)
    assert preview.status_code == 200, preview.text
    assert preview.json()["left_empty"] == ["root_cause_category"]
    made = await world.call("POST", f"{PRB}/{original['id']}/copy", a, a.tech_a, headers=CONSOLE)
    assert made.status_code == 201, made.text
    copy = made.json()
    assert copy["subject"] == f"Mail keeps timing out ({original['display_id']})"
    assert (copy["problem_type"], copy["root_cause_category"]) == ("proactive", None)
    assert copy["display_id"] != original["display_id"]
    named = await world.sql(
        "SELECT new_value FROM field_changes WHERE tenant_id = $1 AND record_id = $2"
        " AND field = 'copied_from'",
        a.tenant,
        uuid.UUID(copy["id"]),
    )
    assert len(named) == 1
    links = await world.call("GET", f"{PRB}/{copy['id']}/links", a, a.tech_a)
    assert links.json() == []  # links are never copied
    assert field_codes(
        await world.call("POST", f"{PRB}/{copy['id']}/incidents", a, a.tech_a, json={})
    ) == {"incident_id": "required"}


# --- templates and the guided life cycle (WP-044a s4; partial REQ-PRB-017, -025) ------------------


# partial REQ-PRB-053: covers criteria 1; missing: AC1 proven. AC2 follow-up action turned into a
#   change linked to review and problem untested. AC3 review printed with the problem and read-only
#   after close untested. (also: test_known_errors_api.py::
#   test_the_review_is_a_closure_rule_for_p1_and_the_listed_priorities)
# partial REQ-PRB-017: covers criteria 1; missing: AC1 proven (standard and major_problem seeded).
#   AC2 template default group filling the create form and AC3 disabled template not offered yet
#   still opening on existing problems are untested for problems. (also: problems.spec.ts:: the
#   major problem template walks the guided analysis)
async def test_the_major_problem_template_runs_the_guided_life_cycle(world: World) -> None:
    """partial REQ-PRB-017 AC1 (two templates), REQ-PRB-025 AC1 (the guided steps, review before
    close)."""
    a = world.a
    listed = (await world.call("GET", f"{PRB}/templates", a, a.admin)).json()
    by_code = {t["code"]: t for t in listed}
    assert set(by_code) == {"standard", "major_problem"}
    assert by_code["standard"]["is_default"]
    assert (by_code["standard"]["lifecycle"], by_code["major_problem"]["lifecycle"]) == (
        "standard",
        "guided_analysis",
    )
    plain = (await new_problem(world, a, a.admin, group_id=str(a.ga))).json()
    assert plain["lifecycle"] == "standard"
    assert "analyse" not in {x["action"] for x in plain["actions"]}
    major = await new_problem(
        world, a, a.admin, group_id=str(a.ga), template_id=by_code["major_problem"]["id"]
    )
    assert major.status_code == 201, major.text
    record = major.json()
    assert record["lifecycle"] == "guided_analysis"

    async def move(action: str, **body: Any) -> dict[str, Any]:  # noqa: ANN401 - JSON
        nonlocal record
        done = await act(world, a, a.admin, record, action, **body)
        assert done.status_code == 200, done.text
        record = dict(done.json())
        return record

    assert (await move("investigate"))["status"] == "gathering_facts"
    assert (await move("analyse"))["status"] == "why_analysis"
    await write_root_cause(world, a, a.admin, record)
    record = (await world.call("GET", f"{PRB}/{record['id']}", a, a.admin)).json()
    assert (await move("confirm_root_cause"))["status"] == "cause_confirmed"
    assert (await move("await_fix"))["status"] == "fix_planned"
    verified = await move("resolve", resolution="<p>Patched the mail relay.</p>")
    assert (verified["status"], verified["status_category"]) == ("fix_verified", "resolved")
    early = await act(world, a, a.admin, record, "close", closure_code="fixed")
    assert problem(early) == (409, "invalid_transition")  # the review comes first
    assert (await move("start_review"))["status"] == "in_review"
    # A major problem closes only with its review written (WP-044b s4, partial REQ-PRB-053).
    unreviewed = await act(world, a, a.admin, record, "close", closure_code="fixed")
    assert problem(unreviewed)[0] == 422
    reviewed = await world.call(
        "PATCH",
        f"{PRB}/{record['id']}",
        a,
        a.admin,
        json={"review_summary": "<p>Monitoring added.</p>"},
        headers={"If-Match": f'"{record["version"]}"', **CONSOLE},
    )
    assert reviewed.status_code == 200, reviewed.text
    record = dict(reviewed.json())
    assert (await move("close", closure_code="fixed"))["status"] == "closed"
    # The catalogue lists both transition sets.
    catalogue = (await world.call("GET", f"{PRB}/settings", a, a.admin)).json()
    sets = {t["lifecycle"] for t in catalogue["transitions"]}
    assert sets == {"standard", "guided_analysis"}
    assert "start_review" in catalogue["actions"]


async def test_a_template_chooses_only_a_life_cycle_of_its_type(world: World) -> None:
    a = world.a
    made = await world.call(
        "POST",
        f"{PRB}/templates",
        a,
        a.admin,
        json={"labels": {"en": "Network problem"}, "lifecycle": "guided_analysis"},
        headers=CONSOLE,
    )
    assert made.status_code == 201, made.text
    assert made.json()["lifecycle"] == "guided_analysis"
    wrong = await world.call(
        "POST",
        f"{PRB}/templates",
        a,
        a.admin,
        json={"labels": {"en": "Odd one"}, "lifecycle": "sideways"},
        headers=CONSOLE,
    )
    assert field_codes(wrong) == {"lifecycle": "invalid_choice"}
    # Incidents have no other transition set.
    on_incident = await world.call(
        "POST",
        "/incidents/templates",
        a,
        a.admin,
        json={"labels": {"en": "Guided incident"}, "lifecycle": "guided_analysis"},
        headers=CONSOLE,
    )
    assert field_codes(on_incident) == {"lifecycle": "invalid_choice"}


# --- investigators (WP-044a s5; partial REQ-PRB-029, ADR-040) -------------------------------------


# partial REQ-PRB-029: covers criteria 1, 3; missing: AC1 and AC3 proven (access to that problem
#   only; removal ends access, 2 history rows + audit). AC2 investigator notified of public notes
#   untested. (also: test_problems_api.py::
#   test_an_investigator_logs_only_their_own_time_and_may_step_down)
# partial REQ-PRB-070: covers criteria 1, 3; missing: AC1 shown with a group-scope role in no group
#   (404 and empty list), not a member seeing its own groups' problems; AC2 (publish to portal
#   disabled with reason) not asserted; AC3 only that the system role exists, not that it can be
#   copied and changed (also: test_problem_manager_role.py::
#   test_the_problem_manager_works_every_problem_and_reads_incidents)
async def test_an_investigator_works_one_problem_and_nothing_more(world: World) -> None:
    """AC1 access to that problem only; AC3 removal ends it, with history; audited (ADR-040)."""
    a = world.a
    narrow = await role(
        world,
        a,
        "Site technician",
        [("problems.view", "group"), ("problems.edit", "group"), ("problems.add_note", "group")],
    )
    granted = await world.call("PUT", f"/users/{a.requester2}/roles/{narrow}", a, a.admin)
    assert granted.status_code in {200, 204}, granted.text
    them = a.requester2  # in no group: their scope reaches no problem
    record = (await new_problem(world, a, a.admin, group_id=str(a.ga))).json()
    other = (await new_problem(world, a, a.admin, group_id=str(a.ga))).json()
    path = f"{PRB}/{record['id']}"
    assert problem(await world.call("GET", path, a, them))[0] == 404
    # Naming needs edit on the problem, and a technician.
    refused = await world.call("PUT", f"{path}/investigators/{them}", a, a.tech_b)
    assert problem(refused)[0] == 403
    not_tech = await world.call("PUT", f"{path}/investigators/{a.requester}", a, a.admin)
    assert field_codes(not_tech) == {"user_id": "not_a_technician"}
    named = await world.call("PUT", f"{path}/investigators/{them}", a, a.tech_a)
    assert named.status_code == 204, named.text
    listed = await world.call("GET", f"{path}/investigators", a, a.admin)
    assert listed.json()["user_ids"] == [str(them)]
    assert listed.json()["people"][str(them)]["display_name"]
    # They see it, live in their list, and work notes, tasks and worklogs on it ...
    assert (await world.call("GET", path, a, them)).status_code == 200
    mine = await world.call("GET", PRB, a, them)
    assert [r["id"] for r in mine.json()["items"]] == [record["id"]]  # this problem only
    assert problem(await world.call("GET", f"{PRB}/{other['id']}", a, them))[0] == 404
    note = await world.call(
        "POST",
        f"{path}/conversation",
        a,
        them,
        json={"kind": "note", "visibility": "private", "body": "<p>Relay logs attached</p>"},
    )
    assert note.status_code == 201, note.text
    task = await world.call("POST", f"{path}/tasks", a, them, json={"title": "Check relay"})
    assert task.status_code == 201, task.text
    done = await world.call(
        "PATCH",
        f"{path}/tasks/{task.json()['id']}",
        a,
        them,
        json={"status": "done"},
        headers={"If-Match": f'"{task.json()["version"]}"'},
    )
    assert done.status_code == 200, done.text
    worklog = await world.call(
        "POST",
        f"{path}/worklogs",
        a,
        them,
        json={
            "worklog_type": "investigation",
            "started_at": "2026-11-05T10:00:00Z",
            "ended_at": "2026-11-05T11:00:00Z",
        },
    )
    assert worklog.status_code == 201, worklog.text
    # ... but never its fields, status or links.
    current = (await world.call("GET", path, a, a.admin)).json()
    edited = await world.call(
        "PATCH",
        path,
        a,
        them,
        json={"subject": "Mine now"},
        headers={"If-Match": f'"{current["version"]}"', **CONSOLE},
    )
    assert problem(edited)[0] == 403
    assert problem(await act(world, a, them, current, "investigate"))[0] == 403
    # Removing them ends the access; history and the audit log name both changes.
    removed = await world.call("DELETE", f"{path}/investigators/{them}", a, a.tech_a)
    assert removed.status_code == 204, removed.text
    assert problem(await world.call("GET", path, a, them))[0] == 404
    history = await world.sql(
        "SELECT old_value, new_value FROM field_changes"
        " WHERE tenant_id = $1 AND record_id = $2 AND field = 'investigator'",
        a.tenant,
        uuid.UUID(record["id"]),
    )
    assert len(history) == 2
    audited = await world.sql(
        "SELECT action FROM audit_entries WHERE tenant_id = $1 AND action LIKE"
        " 'problem.investigator_%' AND outcome = 'done' ORDER BY occurred_at",
        a.tenant,
    )
    assert [r["action"] for r in audited] == [
        "problem.investigator_added",
        "problem.investigator_removed",
    ]


async def test_full_slas_on_problems_are_a_tenant_switch(world: World) -> None:
    """D-140 Q3: target dates by default; response targets only once full SLAs are on."""
    a = world.a
    policies = "/sla/record-types/problem/policies"
    settings_path = "/sla/record-types/problem/settings"
    body = {
        "name": "Problems with a response",
        "targets": [
            {"kind": "first_response", "priority": None, "amount": 4, "unit": "hours"},
            {"kind": "resolution", "priority": None, "amount": 5, "unit": "business_days"},
        ],
    }
    keyed = {**CONSOLE, "Idempotency-Key": str(uuid.uuid4())}
    refused = await world.call("POST", policies, a, a.admin, json=body, headers=keyed)
    assert field_codes(refused) == {"targets.0.kind": "full_sla_off"}
    settings = (await world.call("GET", settings_path, a, a.admin)).json()
    assert settings["full_sla"] is False
    switched = await world.call(
        "PATCH",
        settings_path,
        a,
        a.admin,
        json={"full_sla": True},
        headers={"If-Match": f'"{settings["version"]}"', **CONSOLE},
    )
    assert switched.status_code == 200, switched.text
    assert switched.json()["full_sla"] is True
    keyed = {**CONSOLE, "Idempotency-Key": str(uuid.uuid4())}
    made = await world.call("POST", policies, a, a.admin, json=body, headers=keyed)
    assert made.status_code == 201, made.text
    record = (await new_problem(world, a, a.admin, group_id=str(a.ga))).json()
    assert record["first_response_due_at"] is not None  # the full SLA applies now
    # Every other type has full SLAs already: the switch is not theirs.
    incident = (await world.call("GET", "/sla/record-types/incident/settings", a, a.admin)).json()
    wrong = await world.call(
        "PATCH",
        "/sla/record-types/incident/settings",
        a,
        a.admin,
        json={"full_sla": True},
        headers={"If-Match": f'"{incident["version"]}"', **CONSOLE},
    )
    assert field_codes(wrong) == {"full_sla": "not_allowed"}


async def test_an_investigator_logs_only_their_own_time_and_may_step_down(world: World) -> None:
    """Lane B's review of ADR-040: own worklogs only; no links; one record; the channel too."""
    a = world.a
    narrow = await role(
        world,
        a,
        "Site technician",
        [("problems.view", "group"), ("problems.edit", "group"), ("problems.add_note", "group")],
    )
    await world.call("PUT", f"/users/{a.requester2}/roles/{narrow}", a, a.admin)
    them = a.requester2
    record = (await new_problem(world, a, a.admin, group_id=str(a.ga))).json()
    other = (await new_problem(world, a, a.admin, group_id=str(a.ga))).json()
    path = f"{PRB}/{record['id']}"
    times = {"started_at": "2026-11-05T10:00:00Z", "ended_at": "2026-11-05T11:00:00Z"}
    owners = await world.call(
        "POST", f"{path}/worklogs", a, a.tech_a, json={"worklog_type": "fix", **times}
    )
    assert owners.status_code == 201, owners.text
    channel = {"channel": f"t:{a.tenant}:wi:{record['id']}"}
    token = "/realtime/subscription-token"
    assert (await world.call("POST", token, a, them, json=channel)).status_code == 403
    await world.call("PUT", f"{path}/investigators/{them}", a, a.tech_a)
    assert (await world.call("POST", token, a, them, json=channel)).status_code == 200
    # Someone else's time: never changed, removed or logged in their name.
    foreign = owners.json()
    changed = await world.call(
        "PATCH",
        f"{path}/worklogs/{foreign['id']}",
        a,
        them,
        json={"minutes": 30},
        headers={"If-Match": f'"{foreign["version"]}"'},
    )
    assert problem(changed) == (403, "permission_denied")
    assert changed.json()["params"]["reason"] == "own_worklogs_only"
    removed = await world.call(
        "DELETE",
        f"{path}/worklogs/{foreign['id']}",
        a,
        them,
        headers={"If-Match": f'"{foreign["version"]}"'},
    )
    assert problem(removed)[0] == 403
    for_owner = await world.call(
        "POST",
        f"{path}/worklogs",
        a,
        them,
        json={"worklog_type": "fix", "owner_id": str(a.tech_a), **times},
    )
    assert problem(for_owner)[0] == 403
    mine = await world.call(
        "POST", f"{path}/worklogs", a, them, json={"worklog_type": "investigation", **times}
    )
    assert mine.status_code == 201, mine.text
    # No links, and nothing on another problem.
    incident = await world.create(a, a.admin, group_id=str(a.ga))
    link = await world.call("POST", f"{path}/links", a, them, json={"other_id": str(other["id"])})
    assert problem(link)[0] == 403
    cause = await world.call(
        "POST", f"{path}/incidents", a, them, json={"incident_id": incident["id"]}
    )
    assert problem(cause)[0] in {403, 404}
    elsewhere = await world.call(
        "POST", f"{PRB}/{other['id']}/tasks", a, them, json={"title": "Not mine"}
    )
    assert problem(elsewhere)[0] == 404
    # Stepping down needs no edit right and ends the access, the channel included.
    down = await world.call("DELETE", f"{path}/investigators/{them}", a, them)
    assert down.status_code == 204, down.text
    assert problem(await world.call("GET", path, a, them))[0] == 404
    assert (await world.call("POST", token, a, them, json=channel)).status_code == 403


async def test_a_technician_links_their_incident_to_a_problem_without_a_group(
    world: World,
) -> None:
    """The e2e's case: creating from an incident needs edit on the incident, view on the problem."""
    a = world.a
    incident = await world.create(a, a.admin, group_id=str(a.ga))  # tech_a's group
    made = await world.call(
        "POST",
        f"{PRB}/from-incidents",
        a,
        a.tech_a,
        json={
            "problem": {"subject": "Relay queue overflow", "requester_id": str(a.tech_a)},
            "main_incident_id": incident["id"],
        },
        headers={"Idempotency-Key": str(uuid.uuid4()), **CONSOLE},
    )
    assert made.status_code == 201, made.text
    assert await causes(world, a, incident) == [made.json()["problem"]["display_id"]]
    # Someone who cannot edit the incident still cannot link it.
    other = (await new_problem(world, a, a.admin, group_id=str(a.gb))).json()
    refused = await world.call(
        "POST", f"{PRB}/{other['id']}/incidents", a, a.tech_b, json={"incident_id": incident["id"]}
    )
    assert problem(refused)[0] in {403, 404}
