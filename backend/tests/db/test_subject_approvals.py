"""Approvals for other records (ADR-060): the port, the one decide, the inbox, the policy.

The incident world (org A: admin, lead, three technicians, two requesters; org B for isolation)
with two test kinds registered here: `test_money` (a money kind: its own side never approves,
§5) and `test_plain`. Each shared rule runs for a test kind as the ADR asks (self, delegation,
link, reroute, rules any/all/majority, stages, cancel); the PO's own refusals come with B2.
"""

import json
import uuid
from collections.abc import Iterator, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import text

from app.core.errors import PermissionDenied
from app.core.tenancy import TenantContext
from app.modules.identity_access import Subject, subject_for
from app.modules.work_items import (
    ApprovalSubject,
    ApprovalSummary,
    StageSpec,
    SubjectOutcome,
    SubjectPolicy,
    approval_state_of,
    cancel_approval,
    register_subject_kind,
    request_approval,
    unregister_subject_kind,
)
from app.modules.work_items.domain.approvals import LevelRule
from app.modules.work_items.service import approval_mail
from app.modules.work_items.service import approvals as engine
from app.modules.work_items.service.realtime import ROUTES
from app.modules.work_items.service.subject_approvals import SummaryLine
from app.shared import action_links
from app.shared.events import EventEnvelope
from app.shared.realtime.channels import personal
from tests.db import test_incidents_api
from tests.db.test_approvals_api import approvals, manager_of, waiting
from tests.db.test_incidents_api import CONSOLE, Org, World, problem
from tests.db.test_knowledge_api import _match, _new

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

MONEY, PLAIN = "test_money", "test_plain"


@pytest.fixture(autouse=True)
def kinds() -> Iterator[None]:
    async def summaries(
        session: object, viewer: Subject, ids: Sequence[uuid.UUID]
    ) -> Mapping[uuid.UUID, ApprovalSummary]:
        del session, viewer
        return {
            i: ApprovalSummary(
                title="Laptops",
                icon="cart",
                console_link=f"/x/{i}",
                amount="10.00",
                currency="PKR",
                lines=(
                    SummaryLine("test.needed_by", {"date": "2026-12-18"}),
                    SummaryLine("test.vendor", {"vendor": "Dell"}),
                    SummaryLine("test.items", {"count": "4"}),
                ),
            )
            for i in ids
        }

    register_subject_kind(MONEY, SubjectPolicy(money=True, audit_action="x"), summaries)
    register_subject_kind(PLAIN, SubjectPolicy(money=False, audit_action="y"))
    yield
    unregister_subject_kind(MONEY)
    unregister_subject_kind(PLAIN)


def _subject(org: Org, kind: str = MONEY, **kw: Any) -> ApprovalSubject:  # noqa: ANN401 - fields
    return ApprovalSubject(
        kind=kind,
        id=kw.pop("id", uuid.uuid4()),
        title=kw.pop("title", "Laptops for Lahore"),
        display_id=kw.pop("display_id", "PO-7"),
        requester_id=kw.pop("requester_id", org.requester),
        for_id=kw.pop("for_id", None),
    )


async def _request(world: World, org: Org, subject: ApprovalSubject, *stages: StageSpec) -> int:
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        return await request_approval(session, org.admin, subject, list(stages))


async def _rows(world: World, org: Org, subject: ApprovalSubject) -> list[Any]:
    return await world.sql(
        "SELECT id, approver_id, on_behalf_of_id, state, stage, version, origin, route_reason,"
        " self_approval FROM work_item_approvals WHERE tenant_id = $1 AND subject_id = $2"
        " ORDER BY stage, created_at",
        org.tenant,
        subject.id,
    )


async def _decide(
    world: World,
    org: Org,
    user: uuid.UUID,
    row: Any,  # noqa: ANN401 - an asyncpg record
    decision: str = "approve",
    **body: Any,  # noqa: ANN401 - row, JSON
) -> Any:  # noqa: ANN401 - httpx response
    return await world.call(
        "POST",
        f"/approvals/{row['id']}/decision",
        org,
        user,
        json={"decision": decision, **body},
        headers=_match(row["version"]),
    )


async def _state(world: World, org: Org, subject: ApprovalSubject) -> SubjectOutcome | None:
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        return (await approval_state_of(session, subject.kind, [subject.id]))[subject.id]


async def _decided_events(world: World, org: Org, subject: ApprovalSubject) -> list[dict[str, Any]]:
    rows = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'work_items.approval.decided' ORDER BY created_at",
        org.tenant,
    )
    payloads = [json.loads(r["envelope"])["payload"] for r in rows]
    return [p for p in payloads if p["subject_id"] == str(subject.id)]


async def test_one_stage_any_approves_and_the_module_hears_once(world: World) -> None:
    a = world.a
    subject = _subject(a)
    assert await _request(world, a, subject, StageSpec((a.tech_a, a.tech_b))) == 1
    rows = await _rows(world, a, subject)
    assert [r["state"] for r in rows] == ["pending", "pending"]
    assert all(not r["self_approval"] for r in rows)  # §5: a money row never allows it
    assert await _state(world, a, subject) is SubjectOutcome.PENDING
    # The inbox lists it for each approver, with its module's summary.
    mine = (await world.call("GET", "/approvals/subjects/mine", a, a.tech_a)).json()["items"]
    entry = next(m for m in mine if m["subject_id"] == str(subject.id))
    assert (entry["display_id"], entry["title"]) == ("PO-7", "Laptops for Lahore")
    assert entry["summary"]["amount"] == "10.00"
    decided = await _decide(world, a, a.tech_a, rows[0])
    assert decided.status_code == 200, decided.text
    assert decided.json()["completed"] == "approved"
    after = await _rows(world, a, subject)
    assert [r["state"] for r in after] == ["approved", "not_needed"]
    assert await _state(world, a, subject) is SubjectOutcome.APPROVED
    events = await _decided_events(world, a, subject)
    assert [(e["outcome"], e["round"]) for e in events] == [("approved", 1)]
    # Decided: off the other approver's inbox.
    mine_b = (await world.call("GET", "/approvals/subjects/mine", a, a.tech_b)).json()["items"]
    assert str(subject.id) not in {m["subject_id"] for m in mine_b}


async def test_stages_open_in_turn_and_all_or_majority_decide_a_stage(world: World) -> None:
    a = world.a
    subject = _subject(a, PLAIN)
    await _request(
        world,
        a,
        subject,
        StageSpec((a.tech_a, a.tech_b), LevelRule.ALL),
        StageSpec((a.lead, a.tech_c, a.admin), LevelRule.MAJORITY),
    )
    first = await _rows(world, a, subject)
    assert [r["stage"] for r in first] == [1, 1]  # stage 2 waits
    by_first = {r["approver_id"]: r for r in first}
    assert (await _decide(world, a, a.tech_a, by_first[a.tech_a])).status_code == 200
    assert len(await _rows(world, a, subject)) == 2  # all: one more to go
    assert (await _decide(world, a, a.tech_b, by_first[a.tech_b])).status_code == 200
    second = [r for r in await _rows(world, a, subject) if r["stage"] == 2]
    assert len(second) == 3
    by = {r["approver_id"]: r for r in second}
    await _decide(world, a, a.lead, by[a.lead], "reject", comment="Too much")
    assert await _state(world, a, subject) is SubjectOutcome.PENDING
    await _decide(world, a, a.tech_c, by[a.tech_c], "reject", comment="No")
    assert await _state(world, a, subject) is SubjectOutcome.REJECTED  # 2 of 3 can't approve
    assert [e["outcome"] for e in await _decided_events(world, a, subject)] == ["rejected"]


async def test_a_money_kinds_own_side_never_approves(world: World) -> None:
    """§5: dropped from a stage when it opens, refused at the decision (even as an
    administrator), never offered in the inbox; a stage of only them goes to the administrators."""
    a = world.a
    subject = _subject(a, requester_id=a.tech_a, for_id=a.tech_b)
    await _request(world, a, subject, StageSpec((a.tech_a, a.tech_b, a.lead)))
    rows = await _rows(world, a, subject)
    assert [r["approver_id"] for r in rows] == [a.lead]  # the own side never holds a row
    alone = _subject(a, requester_id=a.tech_c)
    await _request(world, a, alone, StageSpec((a.tech_c,)))
    [held] = await _rows(world, a, alone)
    assert held["approver_id"] is None
    assert (held["origin"], held["route_reason"]) == ("administrators", "self_approval_blocked")
    # The admin may decide an administrators' row, but not their own subject's.
    own = _subject(a, requester_id=a.admin)
    await _request(world, a, own, StageSpec(()))
    [admins] = await _rows(world, a, own)
    assert problem(await _decide(world, a, a.admin, admins)) == (403, "approval_own_side")
    # The coordinator's edge: the requester is the only one who could decide the administrators'
    # row. It stays open with its reason, never approved automatically.
    [still] = await _rows(world, a, own)
    assert (still["state"], still["origin"], still["route_reason"]) == (
        "pending",
        "administrators",
        "no_approver",
    )
    assert await _state(world, a, own) is SubjectOutcome.PENDING
    assert str(own.id) not in {
        m["subject_id"]
        for m in (await world.call("GET", "/approvals/subjects/mine", a, a.admin)).json()["items"]
    }
    refused = await world.sql(
        "SELECT reason_code FROM audit_entries WHERE tenant_id = $1 AND action = 'approval.decided'"
        " AND outcome <> 'done'",
        a.tenant,
    )
    assert "approval_own_side" in {r["reason_code"] for r in refused}
    # A plain kind keeps its own side out only when asked: nothing is dropped.
    plain = _subject(a, PLAIN, requester_id=a.tech_a)
    await _request(world, a, plain, StageSpec((a.tech_a,)))
    assert [r["approver_id"] for r in await _rows(world, a, plain)] == [a.tech_a]


async def _end_delegations(world: World, org: Org) -> None:
    await world.sql(
        "UPDATE approval_delegations SET ended_at = starts_at WHERE tenant_id = $1"
        " AND ended_at IS NULL",
        org.tenant,
    )


async def test_a_delegate_decides_but_never_for_the_own_side(world: World) -> None:
    a = world.a
    await _end_delegations(world, a)
    now = datetime.now(UTC)
    window = {
        "starts_at": (now - timedelta(minutes=1)).isoformat(),
        "ends_at": (now + timedelta(days=2)).isoformat(),
    }
    made = await world.call(
        "POST", "/approval-delegations", a, a.lead,
        json={"delegate_id": str(a.tech_c), **window}, headers=_new(),
    )  # fmt: skip
    assert made.status_code == 201, made.text
    subject = _subject(a)
    await _request(world, a, subject, StageSpec((a.lead,)))
    [row] = await _rows(world, a, subject)
    assert (row["approver_id"], row["on_behalf_of_id"]) == (a.tech_c, a.lead)
    # The delegate's own PO, where the delegator is the approver: never routed to them.
    theirs = _subject(a, requester_id=a.tech_c)
    await _request(world, a, theirs, StageSpec((a.lead,)))
    [kept] = await _rows(world, a, theirs)
    assert (kept["approver_id"], kept["on_behalf_of_id"]) == (a.lead, None)
    # The delegator still may decide the routed one.
    assert (await _decide(world, a, a.lead, row)).status_code == 200
    await _end_delegations(world, a)  # the world's other tests route as before


async def test_the_approval_link_gets_the_same_policy_check(world: World) -> None:
    a = world.a
    own = _subject(a, requester_id=a.admin)
    await _request(world, a, own, StageSpec(()))
    [row] = await _rows(world, a, own)
    handler = engine.ApprovalLinkHandler()
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        admin = await subject_for(session, a.tenant, a.admin)
        summary = await handler.summary(session, admin, row["id"])
        assert (summary["display_id"], summary["can_decide"]) == ("PO-7", False)
        assert summary["lines"] == []  # lines only for someone who may decide it
        with pytest.raises(PermissionDenied) as refused:
            await handler.act(session, admin, row["id"], {"decision": "approve"})
        assert refused.value.instance_code == "approval_own_side"
    other = _subject(a)
    await _request(world, a, other, StageSpec((a.lead,)))
    [lead_row] = await _rows(world, a, other)
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        lead = await subject_for(session, a.tenant, a.lead)
        # The link's approver decides on the kind's summary lines (they may not open the record).
        shown = await handler.summary(session, lead, lead_row["id"])
        # Every line the port gives: the link page is all a no-sign-in approver has (lane B).
        lines = shown["lines"]
        assert isinstance(lines, list)
        assert [line["key"] for line in lines] == [
            "test.needed_by",
            "test.vendor",
            "test.items",
        ]
        done = await handler.act(session, lead, lead_row["id"], {"decision": "approve"})
    assert done["state"] == "approved"


async def test_a_purchase_order_or_disposal_link_always_asks_for_sign_in(world: World) -> None:
    """D-244: link-only is never allowed for another kind's approval (a PO, a disposal), nor for an
    approval the handler can't find: it fails closed to sign-in."""
    a = world.a
    for kind in (MONEY, PLAIN):
        subject = _subject(a, kind)
        await _request(world, a, subject, StageSpec((a.lead,)))
        [row] = await _rows(world, a, subject)
        async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
            assert await engine.ApprovalLinkHandler().sign_in_required(session, row["id"]), kind
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        assert await engine.ApprovalLinkHandler().sign_in_required(session, uuid.uuid4())


async def test_cancel_a_new_round_and_a_leavers_row_goes_to_the_administrators(
    world: World,
) -> None:
    a = world.a
    subject = _subject(a)
    await _request(world, a, subject, StageSpec((a.tech_a,)))
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        assert await cancel_approval(session, a.admin, subject)
    assert await _state(world, a, subject) is SubjectOutcome.CANCELED
    assert [e["outcome"] for e in await _decided_events(world, a, subject)] == ["canceled"]
    assert await _request(world, a, subject, StageSpec((a.tech_a,))) == 2  # asked again
    assert await _state(world, a, subject) is SubjectOutcome.PENDING
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        assert await engine.reroute_from(session, a.tech_a) >= 1
    pending = [r for r in await _rows(world, a, subject) if r["state"] == "pending"]
    assert [(r["approver_id"], r["origin"]) for r in pending] == [(None, "administrators")]


async def test_a_work_items_approval_by_id_is_decided_as_before(world: World) -> None:
    """The one decide: a work item's row through /approvals/{id} goes the existing way."""
    rows = await world.sql(
        "SELECT count(*) AS n FROM work_item_approvals WHERE subject_kind = 'work_item'"
        " AND subject_id IS DISTINCT FROM work_item_id"
    )
    assert rows[0]["n"] == 0  # every work item's row is its own subject (the default)
    missing = await world.call(
        "POST", f"/approvals/{uuid.uuid4()}/decision", world.a, world.a.admin,
        json={"decision": "approve"}, headers=_match(1),
    )  # fmt: skip
    assert problem(missing) == (404, "approval_not_found")


async def test_events_reach_the_inbox_live_and_rows_are_isolated_by_rls(world: World) -> None:
    a, b = world.a, world.b
    subject = _subject(a)
    await _request(world, a, subject, StageSpec((a.tech_a,)))
    rows = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'work_items.approval.subject_changed' ORDER BY created_at DESC LIMIT 1",
        a.tenant,
    )
    envelope = EventEnvelope.model_validate(json.loads(rows[0]["envelope"]))
    assert set(envelope.payload) == {
        "subject_kind", "subject_id", "approval_id", "approver_id", "state", "change",
    }  # fmt: skip
    route = next(r for r in ROUTES if envelope.event_type in r.event_types)
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        effects = await route.route(envelope, session)
    assert personal(a.tenant, a.tech_a).name in {p.channel.name for p in effects.publications}
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        found = await session.scalar(
            text("SELECT count(*) FROM work_item_approvals WHERE subject_kind = :k"), {"k": MONEY}
        )
        assert found == 0
    [row] = await _rows(world, a, subject)
    assert problem(await _decide(world, b, b.admin, row)) == (404, "approval_not_found")


async def test_bulk_skips_another_records_approval_and_a_record_url_cannot_decide_it(
    world: World,
) -> None:
    """Lane A's #ADR-060 notes 1 and 3: a mixed batch decides the request and skips the PO's
    approval with its code (§7); a work item's decision URL never reaches a subject row."""
    a = world.a
    await manager_of(world, a.requester, a.tech_a)
    record = await waiting(world, a)
    [entry] = await approvals(world, a, a.tech_a, record)
    subject = _subject(a)
    await _request(world, a, subject, StageSpec((a.tech_a,)))
    [row] = await _rows(world, a, subject)
    work = {"record_id": record["id"], "approval_id": entry["id"], "version": entry["version"]}
    money = {"record_id": record["id"], "approval_id": str(row["id"]), "version": row["version"]}
    done = await world.call(
        "POST", "/service-requests/approvals/decisions", a, a.tech_a,
        json={"items": [work, money]},
    )  # fmt: skip
    assert done.status_code == 200, done.text
    outcomes = {i["approval_id"]: (i["decided"], i["code"]) for i in done.json()["items"]}
    assert outcomes[entry["id"]] == (True, None)
    assert outcomes[str(row["id"])] == (False, "approval_one_by_one")
    assert [r["state"] for r in await _rows(world, a, subject)] == ["pending"]
    around = await world.call(
        "POST",
        f"/service-requests/{record['id']}/approvals/{row['id']}/decision",
        a,
        a.tech_a,
        json={"decision": "approve"},
        headers=_match(row["version"]),
    )
    assert problem(around)[0] == 404
    assert [r["state"] for r in await _rows(world, a, subject)] == ["pending"]


async def test_a_mail_reply_never_decides_another_records_approval(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lane A's note 2: until PR 2 sends approval mail for other kinds, a reply whose thread
    points at a subject (a stale or forged mail) is no approval reply at all; the row stays."""
    a = world.a
    subject = _subject(a)
    await _request(world, a, subject, StageSpec((a.tech_a,)))

    async def mails(*_: Any, **__: Any) -> list[tuple[uuid.UUID, uuid.UUID, datetime]]:  # noqa: ANN401 - the port's arguments
        return [(subject.id, a.tech_a, datetime.now(UTC) + timedelta(minutes=1))]

    monkeypatch.setattr(approval_mail, "mail_recipients_for", mails)
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        found = await approval_mail.TARGET.decide_from_mail(
            session,
            thread_ids=["<approval@mail.alpha.test>"],
            sender_id=a.tech_a,
            sender_verified=True,
            text="approve",
        )
    assert found is None
    assert [r["state"] for r in await _rows(world, a, subject)] == ["pending"]


async def test_a_refused_link_decision_on_a_money_row_is_audited(world: World) -> None:
    """Lane A's #969 note 2: a link that reaches the own side (forged or stale) is refused by
    the policy, audited, and the row stays open."""
    a = world.a
    own = _subject(a, requester_id=a.admin)
    await _request(world, a, own, StageSpec(()))
    [row] = await _rows(world, a, own)
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        token = await action_links.issue(
            session,
            recipient_id=a.admin,
            action=engine.LINK_ACTION,
            object_type=engine.LINK_OBJECT,
            object_id=row["id"],
            object_version=row["version"],
        )
    used = await world.call(
        "POST",
        "/action-links/use",
        a,
        a.admin,
        json={"token": token, "body": {"decision": "approve"}},
        headers=CONSOLE,
    )
    # The link flow says only that the link no longer works (never why): the policy's refusal
    # reads as revoked, and the decision never happens.
    assert problem(used) == (409, "action_link_revoked")
    audit = await world.sql(
        "SELECT reason_code FROM audit_entries WHERE tenant_id = $1"
        " AND action = 'action_link.used' AND outcome <> 'done'",
        a.tenant,
    )
    assert "action_link_revoked" in {r["reason_code"] for r in audit}
    assert [r["state"] for r in await _rows(world, a, own)] == ["pending"]


# --- the decided event's decider (decided_by) ---------------------------------------------------


async def _deciders(world: World, org: Org, subject: ApprovalSubject) -> list[tuple[str, Any]]:
    """(outcome, decided_by) of each decided event of the subject, oldest first."""
    return [(e["outcome"], e.get("decided_by")) for e in await _decided_events(world, org, subject)]


async def _by_approver(world: World, org: Org, subject: ApprovalSubject) -> dict[Any, Any]:
    return {r["approver_id"]: r for r in await _rows(world, org, subject)}


async def test_decided_by_under_all_is_the_last_approval_or_the_rejection(world: World) -> None:
    a = world.a
    await _end_delegations(world, a)
    every = _subject(a, PLAIN)
    await _request(world, a, every, StageSpec((a.tech_a, a.tech_b), LevelRule.ALL))
    by = await _by_approver(world, a, every)
    assert (await _decide(world, a, a.tech_a, by[a.tech_a])).status_code == 200
    assert await _deciders(world, a, every) == []  # one more to go
    assert (await _decide(world, a, a.tech_b, by[a.tech_b])).status_code == 200
    assert await _deciders(world, a, every) == [("approved", str(a.tech_b))]
    # One rejection ends an `all` stage: the rejecter decided it.
    refused = _subject(a, PLAIN)
    await _request(world, a, refused, StageSpec((a.tech_a, a.tech_b, a.tech_c), LevelRule.ALL))
    by = await _by_approver(world, a, refused)
    assert (await _decide(world, a, a.tech_a, by[a.tech_a])).status_code == 200
    rejected = await _decide(world, a, a.tech_b, by[a.tech_b], "reject", comment="No")
    assert rejected.status_code == 200, rejected.text
    assert await _deciders(world, a, refused) == [("rejected", str(a.tech_b))]


async def test_decided_by_under_any_is_the_first_vote_either_way(world: World) -> None:
    a = world.a
    await _end_delegations(world, a)
    approved = _subject(a, PLAIN)
    await _request(world, a, approved, StageSpec((a.tech_a, a.tech_b)))
    by = await _by_approver(world, a, approved)
    assert (await _decide(world, a, a.tech_b, by[a.tech_b])).status_code == 200
    assert await _deciders(world, a, approved) == [("approved", str(a.tech_b))]
    rejected = _subject(a, PLAIN)
    await _request(world, a, rejected, StageSpec((a.tech_a, a.tech_b)))
    by = await _by_approver(world, a, rejected)
    done = await _decide(world, a, a.tech_a, by[a.tech_a], "reject", comment="No")
    assert done.status_code == 200, done.text
    assert await _deciders(world, a, rejected) == [("rejected", str(a.tech_a))]


async def test_decided_by_under_majority_reached_unreachable_and_split(world: World) -> None:
    """The vote reaching the majority, or making it unreachable. Other kinds have no tie chair
    (D-146 is not offered to them): an exact split rejects, decided by the vote making it."""
    a = world.a
    await _end_delegations(world, a)
    reached = _subject(a, PLAIN)
    await _request(world, a, reached, StageSpec((a.lead, a.tech_c, a.tech_a), LevelRule.MAJORITY))
    by = await _by_approver(world, a, reached)
    await _decide(world, a, a.lead, by[a.lead])
    await _decide(world, a, a.tech_c, by[a.tech_c], "reject", comment="No")
    assert await _deciders(world, a, reached) == []  # 1-1 of 3: still open
    assert (await _decide(world, a, a.tech_a, by[a.tech_a])).status_code == 200
    assert await _deciders(world, a, reached) == [("approved", str(a.tech_a))]
    unreachable = _subject(a, PLAIN)
    await _request(
        world, a, unreachable, StageSpec((a.lead, a.tech_c, a.tech_a), LevelRule.MAJORITY)
    )
    by = await _by_approver(world, a, unreachable)
    await _decide(world, a, a.lead, by[a.lead], "reject", comment="No")
    await _decide(world, a, a.tech_c, by[a.tech_c], "reject", comment="No")
    assert await _deciders(world, a, unreachable) == [("rejected", str(a.tech_c))]
    split = _subject(a, PLAIN)
    four = (a.tech_a, a.tech_b, a.tech_c, a.lead)
    await _request(world, a, split, StageSpec(four, LevelRule.MAJORITY))
    by = await _by_approver(world, a, split)
    await _decide(world, a, a.tech_a, by[a.tech_a])
    await _decide(world, a, a.tech_b, by[a.tech_b])
    await _decide(world, a, a.tech_c, by[a.tech_c], "reject", comment="No")
    assert await _deciders(world, a, split) == []  # 2-1, one to go: a majority still possible
    await _decide(world, a, a.lead, by[a.lead], "reject", comment="No")
    assert await _deciders(world, a, split) == [("rejected", str(a.lead))]  # 2-2 rejects


async def test_decided_by_is_the_last_stages_vote_the_admin_or_none_for_a_cancel(
    world: World,
) -> None:
    a = world.a
    await _end_delegations(world, a)
    staged = _subject(a, PLAIN)
    await _request(world, a, staged, StageSpec((a.tech_a,)), StageSpec((a.tech_b,)))
    [first] = await _rows(world, a, staged)
    assert (await _decide(world, a, a.tech_a, first)).status_code == 200
    assert await _deciders(world, a, staged) == []  # stage 2 opened; nothing completed yet
    second = (await _by_approver(world, a, staged))[a.tech_b]
    assert (await _decide(world, a, a.tech_b, second)).status_code == 200
    assert await _deciders(world, a, staged) == [("approved", str(a.tech_b))]
    # An administrators' row: the administrator who decided it.
    held = _subject(a, PLAIN)
    await _request(world, a, held, StageSpec(()))
    [admins] = await _rows(world, a, held)
    assert admins["approver_id"] is None
    assert (await _decide(world, a, a.admin, admins)).status_code == 200
    assert await _deciders(world, a, held) == [("approved", str(a.admin))]
    # A cancel: nobody's vote completed it.
    withdrawn = _subject(a, PLAIN)
    await _request(world, a, withdrawn, StageSpec((a.tech_a,)))
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        assert await cancel_approval(session, a.admin, withdrawn) is True
    assert await _deciders(world, a, withdrawn) == [("canceled", None)]


# --- refusals: one audit entry per attempt -------------------------------------------------------


async def _attempts(world: World, org: Org, approval_id: Any) -> list[Any]:  # noqa: ANN401 - asyncpg value
    return await world.sql(
        "SELECT action, outcome, reason_code, object_type, details->>'route_action' AS route,"
        " details->>'kind_action' AS kind_action, details->>'subject_kind' AS kind,"
        " details->>'subject_id' AS subject FROM audit_entries"
        " WHERE tenant_id = $1 AND object_id = $2 AND outcome <> 'done'",
        org.tenant,
        str(approval_id),
    )


async def test_other_refusals_keep_the_generic_entry(world: World) -> None:
    """Only a money kind's own side gets the kind's action: a plain kind's refusal, and a money
    kind's not-an-approver refusal, stay one `approval.decided` entry as before."""
    a = world.a
    await _end_delegations(world, a)
    for kind in (PLAIN, MONEY):
        subject = _subject(a, kind)
        await _request(world, a, subject, StageSpec((a.tech_a,)))
        [row] = await _rows(world, a, subject)
        assert problem(await _decide(world, a, a.tech_b, row)) == (403, "not_an_approver")
        [entry] = await _attempts(world, a, row["id"])
        assert (entry["action"], entry["reason_code"], entry["object_type"]) == (
            "approval.decided",
            "not_an_approver",
            "approval",
        )
        assert (entry["route"], entry["kind_action"], entry["kind"]) == (None, None, None)
