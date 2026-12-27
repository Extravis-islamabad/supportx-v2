"""The approval lists' SQL filters agree with the Python rules they replace (the coordinator's
guard 2, lanes A and B's designs on #996). Real PostgreSQL.

`approvals.mine` and `subject_approvals.mine` now filter in SQL (so a page and its count agree
past any limit). Deciding still runs the Python rules, so the two must say the same thing for
every row. Each grid row is a real approval whose columns are then set to one case:

- work items (lane A): branch (staged, workflow, unnamed, named, delegated-from) x self-approval
  allowed or not x who the viewer is on the record (the requester, the person it is for, or a
  third party) x on behalf of someone or not;
- other records (lane B): unnamed, named, delegated-from x self-approval x a money kind or not x
  the viewer as requester, as the person it is for (NULL for_id too), or a third party, and a
  delegate deciding for the requester.

For each viewer (named, approve_any, the type's permission, deactivated) the ids the SQL lists
equal the ids the Python rules keep. Guard 1 is a test too: an approval hidden from someone's
list and decided by them directly through the API is still refused.
"""

import dataclasses
import itertools
import uuid
from collections.abc import Iterator, Mapping, Sequence

import pytest
from sqlalchemy import select

from app.core.tenancy import TenantContext
from app.modules.identity_access import Subject, subject_for
from app.modules.work_items import (
    ApprovalSubject,
    StageSpec,
    SubjectPolicy,
    register_subject_kind,
    request_approval,
    unregister_subject_kind,
)
from app.modules.work_items.domain import approvals as rules
from app.modules.work_items.domain.types import SERVICE_REQUEST
from app.modules.work_items.infra.models import WorkItem, WorkItemApproval
from app.modules.work_items.service import approvals, subject_approvals
from app.modules.work_items.service.access import APPROVE_ANY
from app.modules.work_items.service.approval_stage import requested_for
from tests.db import test_incidents_api
from tests.db.test_approvals_api import waiting
from tests.db.test_incidents_api import Org, World
from tests.db.test_knowledge_api import _match
from tests.db.test_search_api import person

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

MONEY, PLAIN = "parity_money", "parity_plain"


@pytest.fixture(autouse=True)
def kinds() -> Iterator[None]:
    register_subject_kind(MONEY, SubjectPolicy(money=True, audit_action="x"))
    register_subject_kind(PLAIN, SubjectPolicy(money=False, audit_action="y"))
    yield
    unregister_subject_kind(MONEY)
    unregister_subject_kind(PLAIN)


async def _fresh(world: World, org: Org, name: str) -> uuid.UUID:
    return await person(world, org, name, f"{uuid.uuid4().hex[:10]}@example.test")


async def _subjects(world: World, org: Org, users: Mapping[str, uuid.UUID]) -> dict[str, Subject]:
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        found = {k: await subject_for(session, org.tenant, u) for k, u in users.items()}
    # A deactivated person keeps their id (a mailed link compiles it): never offered a decision.
    found["inactive"] = dataclasses.replace(found["viewer"], active=False)
    return found


async def _work_item_rows(world: World, org: Org) -> list[tuple[WorkItemApproval, WorkItem]]:
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        rows = await session.execute(
            select(WorkItemApproval, WorkItem)
            .join(WorkItem, WorkItem.id == WorkItemApproval.work_item_id)
            .where(
                WorkItem.type == SERVICE_REQUEST.code,
                WorkItem.deleted_at.is_(None),
                WorkItemApproval.deleted_at.is_(None),
            )
        )
        return list(rows.tuples().all())


def _python_work_items(
    subject: Subject, rows: Sequence[tuple[WorkItemApproval, WorkItem]]
) -> set[uuid.UUID]:
    """The rules `mine` used to apply in Python: holders, `_may_decide`, `blocked_for_self`."""
    me = subject.user_id
    kept: set[uuid.UUID] = set()
    for row, record in rows:
        held = me in {row.approver_id, row.on_behalf_of_id}
        held = held or (row.approver_id is None and subject.holds(APPROVE_ANY))
        if not held or row.state != rules.ApprovalState.PENDING.value:
            continue
        if not approvals._may_decide(subject, SERVICE_REQUEST, row):  # noqa: SLF001 - the rule compared
            continue
        if rules.blocked_for_self(
            me,
            requested_by=record.requester_id,
            requested_for=requested_for(record),
            self_approval=row.self_approval,
        ):
            continue
        kept.add(row.id)
    return kept


async def _sql_work_items(world: World, org: Org, subject: Subject) -> set[uuid.UUID]:
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        listed = await approvals.mine(session, subject, SERVICE_REQUEST)
        counted = await approvals.count_mine(session, subject, SERVICE_REQUEST)
    assert counted == len(listed)  # under the limit here: the count is the list
    return {p.approval.id for p in listed}


async def test_work_item_list_sql_equals_the_python_rules_over_every_branch(world: World) -> None:
    a = world.a
    viewer, third = await _fresh(world, a, "Parity Viewer"), await _fresh(world, a, "Parity Third")
    # A workflow row: purpose 'workflow' with an instance and a command (CHECKs workflow_instance
    # and workflow_pair), as test_inactive_approver makes one; no foreign key to an instance.
    branches = ("staged", "workflow", "unnamed", "named", "delegated")
    grid = list(
        itertools.product(branches, (True, False), ("requester", "for", "third"), (False, True))
    )
    for branch, self_ok, actor, behalf in grid:
        record = await waiting(world, a)
        record_id = uuid.UUID(record["id"])
        approver = {"unnamed": None, "delegated": third}.get(branch, viewer)
        on_behalf_of = viewer if branch == "delegated" else None
        await world.sql(
            # origin follows the approver (CHECK administrators_no_person).
            "UPDATE work_item_approvals SET approver_id = $2, on_behalf_of_id = $3,"
            " self_approval = $4, record_stage = $5, purpose = $6::text,"
            " origin = CASE WHEN $2::uuid IS NULL THEN 'administrators' ELSE 'named' END,"
            " workflow_instance_id = CASE WHEN $6::text = 'workflow' THEN gen_random_uuid() END,"
            " workflow_command = CASE WHEN $6::text = 'workflow' THEN 'ask' END"
            " WHERE work_item_id = $1",
            record_id,
            approver,
            on_behalf_of,
            self_ok,
            "s1" if branch == "staged" else None,
            "workflow" if branch == "workflow" else "record",
        )
        requester = viewer if actor == "requester" else third
        for_whom = viewer if actor == "for" else (third if behalf else None)
        await world.sql(
            "UPDATE work_items SET requester_id = $2, on_behalf_of_id = $3 WHERE id = $1",
            record_id,
            requester,
            for_whom,
        )
    subjects = await _subjects(
        world, a, {"viewer": viewer, "admin": a.admin, "lead": a.lead, "requester": a.requester}
    )
    rows = await _work_item_rows(world, a)
    for name, subject in subjects.items():
        expected = _python_work_items(subject, rows)
        assert await _sql_work_items(world, a, subject) == expected, name
    # The grid really exercises the rules: the viewer is offered some rows and refused others.
    offered = _python_work_items(subjects["viewer"], rows)
    assert 0 < len(offered) < len(grid)


async def _subject_rows(world: World, org: Org) -> list[WorkItemApproval]:
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        return list(
            await session.scalars(
                select(WorkItemApproval).where(
                    WorkItemApproval.subject_kind.in_([MONEY, PLAIN]),
                    WorkItemApproval.deleted_at.is_(None),
                )
            )
        )


def _python_subjects(subject: Subject, rows: Sequence[WorkItemApproval]) -> set[uuid.UUID]:
    """The rules `subject_approvals.mine` used to apply in Python."""
    me = subject.user_id
    kept: set[uuid.UUID] = set()
    for row in rows:
        held = me in {row.approver_id, row.on_behalf_of_id}
        held = held or (row.approver_id is None and subject.holds(APPROVE_ANY))
        if not held or row.state != rules.ApprovalState.PENDING.value:
            continue
        if subject_approvals.may_decide(subject, row) and not subject_approvals.own_side_refused(
            subject, row
        ):
            kept.add(row.id)
    return kept


async def test_other_record_list_sql_equals_the_python_rules_over_every_branch(
    world: World,
) -> None:
    a = world.a
    viewer, third = (
        await _fresh(world, a, "Subject Viewer"),
        await _fresh(world, a, "Subject Third"),
    )
    grid = list(
        itertools.product(
            (
                "unnamed",
                "unnamed_with_behalf",  # lane B's edge: no approver, on_behalf_of_id set
                "named",
                "delegated_for_requester",
                "delegated_other",
            ),
            (True, False),
            (MONEY, PLAIN),
            ("requester", "for", "third", "for_null"),
        )
    )
    for branch, self_ok, kind, actor in grid:
        subject_id = uuid.uuid4()
        requester = viewer if actor == "requester" else third
        for_id = {"for": viewer, "for_null": None}.get(actor, third)
        made = ApprovalSubject(
            kind=kind,
            id=subject_id,
            title="Parity",
            display_id="PR-1",
            requester_id=requester,
            for_id=for_id,
        )
        async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
            await request_approval(session, a.admin, made, [StageSpec((third,))])
        # The case: who it is named to, whom a delegate decides for, and self-approval.
        approver = {"unnamed": None, "unnamed_with_behalf": None}.get(branch, viewer)
        behalf = {
            "delegated_for_requester": requester,
            "delegated_other": a.lead,
            "unnamed_with_behalf": requester,
        }.get(branch)
        await world.sql(
            "UPDATE work_item_approvals SET approver_id = $2, on_behalf_of_id = $3,"
            " self_approval = $4, origin = CASE WHEN $2::uuid IS NULL THEN 'administrators'"
            " ELSE 'named' END WHERE subject_id = $1",
            subject_id,
            approver,
            behalf,
            self_ok,
        )
    subjects = await _subjects(
        world, a, {"viewer": viewer, "admin": a.admin, "third": third, "lead": a.lead}
    )
    rows = await _subject_rows(world, a)
    for name, subject in subjects.items():
        expected = _python_subjects(subject, rows)
        async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
            listed = await subject_approvals.mine(session, subject)
            counted = await subject_approvals.count_mine(session, subject)
        got = {p.row.id for p in listed if p.row.subject_kind in (MONEY, PLAIN)}
        assert got == expected, name
        assert counted >= len(got)  # other kinds in the world may wait for them too
    offered = _python_subjects(subjects["viewer"], rows)
    assert 0 < len(offered) < len(grid)


async def test_a_hidden_approval_decided_directly_is_still_refused(world: World) -> None:
    """Guard 1: only listing changed. The requester's own PO is never in their list, and deciding
    it straight through the API is refused by the engine's own check."""
    a = world.a
    buyer = await _fresh(world, a, "Own PO Buyer")
    made = ApprovalSubject(
        kind=MONEY,
        id=uuid.uuid4(),
        title="My own order",
        display_id="PO-OWN",
        requester_id=buyer,
        for_id=None,
    )
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        await request_approval(session, a.admin, made, [StageSpec((a.lead,))])
    # The approval is put on the buyer themselves (as a misconfigured stage might).
    await world.sql(
        "UPDATE work_item_approvals SET approver_id = $2 WHERE subject_id = $1", made.id, buyer
    )
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        subject = await subject_for(session, a.tenant, buyer)
        listed = await subject_approvals.mine(session, subject)
    assert made.id not in {p.row.subject_id for p in listed}  # hidden from their list
    (row,) = await world.sql(
        "SELECT id, version FROM work_item_approvals WHERE subject_id = $1", made.id
    )
    decided = await world.call(
        "POST",
        f"/approvals/{row['id']}/decision",
        a,
        buyer,
        json={"decision": "approve"},
        headers=_match(row["version"]),
    )
    assert decided.status_code in {403, 409}, decided.text  # refused, as before this PR
    (after,) = await world.sql("SELECT state FROM work_item_approvals WHERE id = $1", row["id"])
    assert after["state"] == "pending"
