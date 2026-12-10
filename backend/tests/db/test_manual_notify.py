"""REQ-NTF-025: a notification by hand from a problem (Release 1 scope). Real PostgreSQL.

- AC1: the requesters of the linked incidents get it once each, on their most recent open
  incident, else their most recently resolved one, never a closed one (a reply would reopen it);
  a reply never changes the incident's status (the coordinator's details 1 and 2).
- Technicians get one notice each, through the engine (`work_items.manual.notice`, IDs only).
- AC2: the problem's history keeps it under the system filter (an automation ref with counts);
  the audit log the counts, never an address.
- The count is confirmed (409 when it moved), capped, and only for the problem's editors.
"""

import uuid
from typing import Any

import pytest

from app.modules.work_items.service import manual_notify
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import CONSOLE, Org, World, problem
from tests.db.test_problems_api import PRB, new_problem

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixture, re-used


async def _link(world: World, org: Org, prb: dict[str, Any], incident: dict[str, Any]) -> None:
    linked = await world.call(
        "POST", f"{PRB}/{prb['id']}/incidents", org, org.admin, json={"incident_id": incident["id"]}
    )
    assert linked.json() == {"linked": True}, linked.text


async def _state(world: World, org: Org, incident: dict[str, Any], category: str) -> None:
    await world.sql(
        "UPDATE work_items SET status_category = $1, resolved_at = now() WHERE tenant_id = $2"
        " AND id = $3",
        category,
        org.tenant,
        uuid.UUID(incident["id"]),
    )


async def _replies(world: World, org: Org, incident: dict[str, Any]) -> int:
    rows = await world.sql(
        "SELECT count(*) AS n FROM work_item_conversations WHERE tenant_id = $1"
        " AND work_item_id = $2 AND kind = 'reply'",
        org.tenant,
        uuid.UUID(incident["id"]),
    )
    return int(rows[0]["n"])


async def _send(world: World, org: Org, prb: dict[str, Any], user: uuid.UUID, **body: Any) -> Any:  # noqa: ANN401 - httpx response
    return await world.call(
        "POST",
        f"{PRB}/{prb['id']}/notify",
        org,
        user,
        json={"title": "Mail is back", "body": "<p>Fixed at 10:00</p>", **body},
        headers=CONSOLE,
    )


async def test_req_ntf_025_ac1_each_requester_once_on_the_right_incident(world: World) -> None:
    a = world.a
    prb = (await new_problem(world, a, a.admin)).json()
    # Requester: one resolved incident (older) and one open (newer) -> the open one.
    resolved = await world.create(a, a.admin, group_id=str(a.ga))
    opened = await world.create(a, a.admin, group_id=str(a.ga))
    # Requester 2: only a resolved incident -> that one, still resolved after the reply.
    only_resolved = await world.create(
        a, a.admin, group_id=str(a.ga), requester_id=str(a.requester2)
    )
    for incident in (resolved, opened, only_resolved):
        await _link(world, a, prb, incident)
    await _state(world, a, resolved, "resolved")
    await _state(world, a, only_resolved, "resolved")
    preview = await world.call(
        "POST",
        f"{PRB}/{prb['id']}/notify/preview",
        a,
        a.admin,
        json={"sets": ["linked_requesters"]},
        headers=CONSOLE,
    )
    assert preview.status_code == 200, preview.text
    assert (preview.json()["requesters"], preview.json()["count"]) == (2, 2)
    moved = await _send(world, a, prb, a.admin, sets=["linked_requesters"], expected_count=3)
    assert problem(moved) == (409, "notify_count_changed")
    sent = await _send(world, a, prb, a.admin, sets=["linked_requesters"], expected_count=2)
    assert sent.status_code == 200, sent.text
    assert sent.json()["requesters"] == 2
    before_replies = {i["id"]: 0 for i in (resolved, opened, only_resolved)}
    assert await _replies(world, a, opened) == before_replies[opened["id"]] + 1
    assert await _replies(world, a, resolved) == 0  # the open one was chosen
    assert await _replies(world, a, only_resolved) == 1
    # Detail 2: never reopened, status unchanged.
    still = await world.fresh(a, only_resolved)
    assert still["status_category"] == "resolved"
    # AC2: the problem's history, under the system filter, counts only.
    history = await world.call("GET", f"{PRB}/{prb['id']}/history?actors=automation", a, a.admin)
    refs = [e.get("automation") for e in history.json()["items"]]
    assert {"kind": "manual_notification", "requesters": 2}.items() <= next(
        r for r in refs if r and r.get("kind") == "manual_notification"
    ).items()
    audited = await world.sql(
        "SELECT details::text AS d FROM audit_entries WHERE tenant_id = $1"
        " AND action = 'work_item.notified' AND object_id = $2",
        a.tenant,
        prb["id"],
    )
    assert len(audited) == 1
    assert "@" not in audited[0]["d"]  # counts, never an address


async def test_a_requester_with_only_closed_incidents_is_left_out(world: World) -> None:
    a = world.a
    prb = (await new_problem(world, a, a.admin)).json()
    closed = await world.create(a, a.admin, group_id=str(a.ga), requester_id=str(a.requester2))
    await _link(world, a, prb, closed)
    await _state(world, a, closed, "closed")
    preview = await world.call(
        "POST",
        f"{PRB}/{prb['id']}/notify/preview",
        a,
        a.admin,
        json={"sets": ["linked_requesters"]},
        headers=CONSOLE,
    )
    assert (preview.json()["count"], preview.json()["left_out"]) == (0, 1)


async def test_technicians_get_one_notice_each_through_the_engine(world: World) -> None:
    a = world.a
    prb = (await new_problem(world, a, a.admin)).json()
    first = await world.create(a, a.admin, group_id=str(a.ga), technician_id=str(a.tech_a))
    second = await world.create(a, a.admin, group_id=str(a.ga), technician_id=str(a.tech_a))
    for incident in (first, second):
        await _link(world, a, prb, incident)
    sent = await _send(world, a, prb, a.admin, sets=["linked_technicians"], expected_count=1)
    assert sent.status_code == 200, sent.text
    events = await world.sql(
        "SELECT envelope::text AS body FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'work_items.manual.notice'",
        a.tenant,
    )
    mine = [e["body"] for e in events if str(a.tech_a) in e["body"]]
    assert len(mine) == 1  # once, on one of their incidents
    assert "@" not in mine[0]  # IDs only, never an address


async def test_the_cap_and_the_editors_right(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    a = world.a
    prb = (await new_problem(world, a, a.admin)).json()
    for requester in (a.requester, a.requester2):
        incident = await world.create(a, a.admin, group_id=str(a.ga), requester_id=str(requester))
        await _link(world, a, prb, incident)
    monkeypatch.setattr(manual_notify, "CAP", 1)
    capped = await _send(world, a, prb, a.admin, sets=["linked_requesters"], expected_count=2)
    assert problem(capped) == (409, "notify_too_many")
    refused = await _send(world, a, prb, a.requester2, sets=["linked_requesters"], expected_count=2)
    assert problem(refused)[0] == 403
