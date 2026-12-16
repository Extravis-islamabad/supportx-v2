"""One count for the portal inbox, the home tile and the menu badge (Haider 12-16). Real Postgres.

Tariq's tile said 7 while his inbox said 6: two queries refreshed by different events. Now the
summary's `approvals` and GET /portal/approvals come from the same service call (portal_inbox),
over service requests, changes AND other records (ADR-060, the coordinator's addition). Lane B's
conditions: a requester-side approver sees the amount on their own PO approval (D-184), and a
count that may be cut says so (`capped`, "200+") even when the filters left fewer than 200.
"""

import uuid
from collections.abc import Iterator, Mapping, Sequence
from typing import Any

import pytest

from app.core.tenancy import TenantContext
from app.modules.identity_access import Subject
from app.modules.work_items import (
    ApprovalSubject,
    ApprovalSummary,
    StageSpec,
    SubjectPolicy,
    register_subject_kind,
    request_approval,
    unregister_subject_kind,
)
from app.modules.work_items.service.approvals import MINE_LIMIT
from tests.db import test_incidents_api
from tests.db.test_incidents_api import Org, World
from tests.db.test_knowledge_api import _match
from tests.db.test_search_api import person

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

ORDER, NOTE = "test_order", "test_note"  # a money kind with a portal page; a plain one without
PORTAL = {"X-SupportX-Client": "portal"}


@pytest.fixture(autouse=True)
def kinds() -> Iterator[None]:
    async def orders(
        session: object, viewer: Subject, ids: Sequence[uuid.UUID]
    ) -> Mapping[uuid.UUID, ApprovalSummary]:
        del session, viewer
        return {
            i: ApprovalSummary(
                title="Laptops",
                icon="cart",
                console_link=f"/purchasing/{i}",
                portal_link=f"/orders/{i}",
                amount="1020.00",
                currency="PKR",
            )
            for i in ids
        }

    register_subject_kind(ORDER, SubjectPolicy(money=True, audit_action="x"), orders)
    register_subject_kind(NOTE, SubjectPolicy(money=False, audit_action="y"))
    yield
    unregister_subject_kind(ORDER)
    unregister_subject_kind(NOTE)


async def _fresh(world: World, org: Org, name: str) -> uuid.UUID:
    return await person(world, org, name, f"{uuid.uuid4().hex[:10]}@example.test")


async def _ask(
    world: World,
    org: Org,
    approver: uuid.UUID,
    *,
    kind: str = ORDER,
    requester: uuid.UUID | None = None,
    display_id: str = "PO-1",
) -> uuid.UUID:
    subject = ApprovalSubject(
        kind=kind,
        id=uuid.uuid4(),
        title="Laptops for Lahore",
        display_id=display_id,
        requester_id=requester or org.requester,
        for_id=None,
    )
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        await request_approval(session, org.admin, subject, [StageSpec((approver,))])
    return subject.id


async def _counts(world: World, org: Org, user: uuid.UUID) -> tuple[dict[str, Any], dict[str, Any]]:
    summary = await world.call("GET", "/portal/summary", org, user, headers=PORTAL)
    inbox = await world.call("GET", "/portal/approvals", org, user, headers=PORTAL)
    assert summary.status_code == 200, summary.text
    assert inbox.status_code == 200, inbox.text
    return summary.json(), inbox.json()


def _listed(inbox: dict[str, Any]) -> int:
    return (
        len(inbox["service_requests"]["items"])
        + len(inbox["changes"]["items"])
        + len(inbox["subjects"]["items"])
    )


async def test_the_tile_badge_and_inbox_are_one_count_before_and_after_a_decision(
    world: World,
) -> None:
    a = world.a
    buyer = await _fresh(world, a, "Finance Approver")
    await _ask(world, a, buyer, display_id="PO-11")
    await _ask(world, a, buyer, kind=NOTE, display_id="NT-12")
    summary, inbox = await _counts(world, a, buyer)
    assert summary["approvals"] == inbox["count"] == _listed(inbox) == 2
    assert (summary["approvals_capped"], inbox["capped"]) == (False, False)
    (row,) = await world.sql(
        "SELECT id, version FROM work_item_approvals WHERE tenant_id = $1 AND approver_id = $2"
        " AND subject_display_id = 'PO-11'",
        a.tenant,
        buyer,
    )
    decided = await world.call(
        "POST",
        f"/approvals/{row['id']}/decision",
        a,
        buyer,
        json={"decision": "approve"},
        headers={**_match(row["version"]), **PORTAL},
    )
    assert decided.status_code == 200, decided.text
    summary, inbox = await _counts(world, a, buyer)
    assert summary["approvals"] == inbox["count"] == _listed(inbox) == 1  # both drop together


async def test_a_requester_side_approver_sees_the_amount_on_their_own_approval(
    world: World,
) -> None:
    """Lane B / D-184: an approver sees what they approve, without purchase_orders.view_costs;
    and the portal gets the portal link (the screen never falls back to the console's)."""
    a = world.a
    approver = await _fresh(world, a, "Requester Side Approver")
    await _ask(world, a, approver, display_id="PO-21")
    _, inbox = await _counts(world, a, approver)
    (item,) = inbox["subjects"]["items"]
    assert (item["summary"]["amount"], item["summary"]["currency"]) == ("1020.00", "PKR")
    assert item["summary"]["portal_link"] == f"/orders/{item['subject_id']}"


async def test_a_cut_list_says_at_least_even_when_filters_leave_fewer(world: World) -> None:
    """Lane B's case: the read stops at MINE_LIMIT and the filters then drop some (here a kind
    no longer registered, which `mine` leaves out), so fewer than MINE_LIMIT come back; the count
    still says it may be more."""
    a = world.a
    busy = await _fresh(world, a, "Busy Approver")
    gone, dropped = "test_gone", 60
    register_subject_kind(gone, SubjectPolicy(money=False, audit_action="z"))
    try:
        for n in range(dropped):  # the oldest: read within the limit, then left out
            await _ask(world, a, busy, kind=gone, display_id=f"GN-{n}")
    finally:
        unregister_subject_kind(gone)
    for n in range(MINE_LIMIT + 1 - dropped):
        await _ask(world, a, busy, display_id=f"PO-{n}")
    summary, inbox = await _counts(world, a, busy)
    assert inbox["count"] == MINE_LIMIT - dropped  # what came back: 140 of 201 waiting
    assert (summary["approvals_capped"], inbox["capped"]) == (True, True)  # "140+" on screen
    assert summary["approvals"] == inbox["count"]
