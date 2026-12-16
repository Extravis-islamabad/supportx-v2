"""Orders of several catalogue items (WP-047b S4b-1; REQ-SR-013). Real Postgres.

One request per line in one transaction (AC1): a bad line leaves nothing, its error under
`lines.<i>`; a retried Idempotency-Key gives the first order. Reading shows only the requests
the reader may see, with how many more there are. The order closes when its last request ends
and opens again with one (AC3), idempotently. RLS keeps another tenant out.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

import asyncpg
import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError

from app.core.database import Database, create_engine
from app.core.tenancy import TenantContext
from app.modules.work_items.infra.models import ServiceRequestOrder
from app.modules.work_items.service import orders, request_raise
from app.shared.events import Actor, EventEnvelope, claim
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_approvals_api import MANAGER, manager_of
from tests.db.test_incidents_api import CONSOLE, Org, World
from tests.db.test_search_api import person
from tests.db.test_service_requests_api import an_item

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world"]  # the fixture, re-used

ORDERS = "/service-requests/orders"


async def submit(
    world: World, org: Org, user: uuid.UUID, lines: list[dict[str, Any]], key: str | None = None
) -> Any:  # noqa: ANN401 - the response
    return await world.call(
        "POST",
        ORDERS,
        org,
        user,
        json={"lines": lines},
        headers={"Idempotency-Key": key or str(uuid.uuid4()), **CONSOLE},
    )


def line(item: dict[str, Any], model: str = "air", **over: Any) -> dict[str, Any]:  # noqa: ANN401
    return {
        "catalog_item_id": item["id"],
        "answers": {"model": model},
        "subject": "New laptop for the team",
        **over,
    }


async def children(world: World, order_id: str) -> list[dict[str, Any]]:
    rows = await world.sql(
        "SELECT id, display_id, status, status_category FROM work_items"
        " WHERE order_id = $1 ORDER BY created_at",
        uuid.UUID(order_id),
    )
    return [dict(r) for r in rows]


async def test_ac1_one_request_per_line_in_one_order(world: World) -> None:
    a = world.a
    laptop, monitor = await an_item(world, a), await an_item(world, a)
    made = await submit(world, a, a.requester, [line(laptop), line(monitor, "pro")])
    assert made.status_code == 201, made.text
    body = made.json()
    assert body["display_id"].startswith("ORD-")
    assert uuid.UUID(body["id"]).version == 7
    assert (body["status"], body["source"], body["hidden"]) == ("open", "cart", 0)
    kids = await children(world, body["id"])
    assert len(kids) == 2
    assert [r["id"] for r in body["requests"]] == [str(k["id"]) for k in kids]
    assert {r["part"] for r in body["requests"]} == {"in_progress"}
    # The portal's request page finds its order from the request (the "Part of" strip).
    shown = await world.call("GET", f"/portal/service-requests/{kids[0]['id']}", a, a.requester)
    assert shown.status_code == 200, shown.text
    assert shown.json()["order_id"] == body["id"]
    events = await world.sql(
        "SELECT event_type FROM outbox_events WHERE aggregate_id = $1", body["id"]
    )
    assert [e["event_type"] for e in events] == ["work_items.order.submitted"]


async def test_ac1_a_bad_line_leaves_nothing_and_says_which(world: World) -> None:
    a = world.a
    good = await an_item(world, a)
    before = await world.sql("SELECT count(*) AS n FROM service_request_orders")
    raised = await world.sql("SELECT count(*) AS n FROM work_items WHERE tenant_id = $1", a.tenant)
    bad = line(good, "not-a-choice")
    made = await submit(world, a, a.requester, [line(good), bad])
    assert made.status_code == 422, made.text
    fields = [e["field"] for e in made.json()["errors"]]
    assert fields, made.text
    assert all(f.startswith("body.lines.1.") for f in fields), fields
    after = await world.sql("SELECT count(*) AS n FROM service_request_orders")
    assert after[0]["n"] == before[0]["n"]  # all or none: no order ...
    now = await world.sql("SELECT count(*) AS n FROM work_items WHERE tenant_id = $1", a.tenant)
    assert now[0]["n"] == raised[0]["n"]  # ... and no first request


async def test_ac1_a_retried_key_returns_the_first_order(world: World) -> None:
    a = world.a
    item = await an_item(world, a)
    key = str(uuid.uuid4())
    first = await submit(world, a, a.requester, [line(item)], key)
    again = await submit(world, a, a.requester, [line(item)], key)
    assert (first.status_code, again.status_code) == (201, 201), again.text
    assert first.json()["id"] == again.json()["id"]
    assert len(await children(world, first.json()["id"])) == 1


async def test_a_failed_order_uses_no_order_number(world: World) -> None:
    """All or none (lane A's review): the ORD counter rolls back with the rest."""
    a = world.a
    item = await an_item(world, a)
    first = await submit(world, a, a.requester, [line(item)])
    failed = await submit(world, a, a.requester, [line(item, "not-a-choice")])
    assert failed.status_code == 422, failed.text
    second = await submit(world, a, a.requester, [line(item)])
    number = int(first.json()["display_id"].split("-")[1])
    assert second.json()["display_id"] == f"ORD-{number + 1}"
    assert failed.json().get("id") is None


async def test_an_order_whose_requests_are_born_ended_starts_closed(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lane A's review: a request ended as it is raised (a rule closing it) sends no status
    change, so the order must start closed rather than wait for one forever."""
    a = world.a
    item = await an_item(world, a)
    real = request_raise.raise_record

    async def born_rejected(*args: Any, **kwargs: Any) -> Any:  # noqa: ANN401 - passed through
        view = await real(*args, **kwargs)
        view.record.status, view.record.status_category = "rejected", "closed"
        return view

    monkeypatch.setattr(request_raise, "raise_record", born_rejected)
    made = await submit(world, a, a.requester, [line(item)])
    assert made.status_code == 201, made.text
    assert made.json()["status"] == "closed"
    assert made.json()["closed_at"] is not None


async def test_more_than_twenty_lines_is_refused(world: World) -> None:
    a = world.a
    item = await an_item(world, a)
    made = await submit(world, a, a.requester, [line(item)] * 21)
    assert made.status_code == 422, made.text
    assert [e["field"] for e in made.json()["errors"]] == ["body.lines"], made.text


async def test_reading_shows_only_what_the_reader_sees(world: World) -> None:
    a, b = world.a, world.b
    item = await an_item(world, a)
    made = await submit(world, a, a.requester, [line(item), line(item, "pro")])
    order_id = made.json()["id"]
    own = await world.call("GET", f"{ORDERS}/{order_id}", a, a.requester)
    assert own.status_code == 200, own.text
    assert (len(own.json()["requests"]), own.json()["hidden"]) == (2, 0)
    # Someone who sees none of it and isn't its requester: not found (no existence leak).
    stranger = await world.call("GET", f"{ORDERS}/{order_id}", a, a.requester2)
    assert stranger.status_code == 404, stranger.text
    # Another tenant (RLS): not found either.
    other = await world.call("GET", f"{ORDERS}/{order_id}", b, b.admin)
    assert other.status_code == 404, other.text


async def test_a_partial_reader_sees_counts_of_what_they_see_and_no_hidden_count(
    world: World,
) -> None:
    """Lane A's and the coordinator's review: a reader of only some requests gets counts over
    those, and is not told how many more there are."""
    a = world.a
    tag = uuid.uuid4().hex[:8]
    boss = await person(world, a, "Order Manager", f"order.manager.{tag}@example.test")
    member = await person(world, a, "Order Member", f"order.member.{tag}@example.test")
    await manager_of(world, member, boss)
    needs_boss = await an_item(world, a, **MANAGER)  # the manager approves this one only
    plain = await an_item(world, a)
    made = await submit(world, a, member, [line(needs_boss), line(plain)])
    assert made.status_code == 201, made.text
    order_id = made.json()["id"]
    theirs = await world.call("GET", f"{ORDERS}/{order_id}", a, member)
    assert theirs.json()["hidden"] == 0  # the requester is told (they raised them all)
    seen = await world.call("GET", f"{ORDERS}/{order_id}", a, boss)
    assert seen.status_code == 200, seen.text
    body = seen.json()
    assert len(body["requests"]) == 1  # the one they approve
    assert body["hidden"] is None  # never told how many more
    assert sum(p["count"] for p in body["progress"]) == 1


async def _status_changed(org: Org, record_id: str) -> EventEnvelope:
    return EventEnvelope(
        event_id=uuid.uuid4(),
        event_type="work_items.work_item.status_changed",
        schema_version=1,
        tenant_id=org.tenant,
        actor=Actor.system("tests"),
        occurred_at=datetime.now(UTC),
        aggregate_type="work_item",
        aggregate_id=record_id,
        payload={"work_item_id": record_id, "type": "service_request"},
    )


async def _deliver(world: World, envelope: EventEnvelope) -> bool | None:
    """One delivery as the consumer worker makes it (None: already processed)."""
    database = Database(
        create_engine(world.db.app_url, application_name="tests", use_null_pool=True)
    )
    try:
        async with database.tenant_session(TenantContext(envelope.tenant_id)) as session:
            if not await claim(session, orders.ORDER_STATUS.name, envelope):
                return None
            return await orders.on_child_status(envelope, session)
    finally:
        await database.dispose()


async def _set(world: World, record_id: Any, status: str, category: str) -> None:  # noqa: ANN401
    await world.sql(
        "UPDATE work_items SET status = $1, status_category = $2 WHERE id = $3",
        status,
        category,
        record_id,
    )


async def test_ac3_closes_with_its_last_request_and_reopens_idempotently(world: World) -> None:
    a = world.a
    item = await an_item(world, a)
    made = await submit(world, a, a.requester, [line(item), line(item, "pro")])
    order_id = made.json()["id"]
    first, second = await children(world, order_id)
    await _set(world, first["id"], "closed", "closed")
    assert await _deliver(world, await _status_changed(a, str(first["id"]))) is False  # one open
    await _set(world, second["id"], "rejected", "closed")
    closing = await _status_changed(a, str(second["id"]))
    assert await _deliver(world, closing) is True
    (row,) = await world.sql(
        "SELECT status, closed_at, version FROM service_request_orders WHERE id = $1",
        uuid.UUID(order_id),
    )
    assert (row["status"], row["closed_at"] is not None, row["version"]) == ("closed", True, 2)
    assert await _deliver(world, closing) is None  # the same event again: claimed already
    # A fresh event with nothing changed (a replay by another path) changes nothing either.
    assert await _deliver(world, await _status_changed(a, str(second["id"]))) is False
    # One reopens: so does the order.
    await _set(world, first["id"], "in_progress", "open")
    assert await _deliver(world, await _status_changed(a, str(first["id"]))) is True
    (row,) = await world.sql(
        "SELECT status, closed_at FROM service_request_orders WHERE id = $1", uuid.UUID(order_id)
    )
    assert (row["status"], row["closed_at"]) == ("open", None)
    events = await world.sql(
        "SELECT event_type FROM outbox_events WHERE aggregate_id = $1"
        " ORDER BY envelope->>'occurred_at'",
        order_id,
    )
    assert [e["event_type"] for e in events] == [
        "work_items.order.submitted",
        "work_items.order.changed",
        "work_items.order.changed",
    ]


async def test_rls_another_tenant_never_reads_or_writes_orders(world: World) -> None:
    a, b = world.a, world.b
    item = await an_item(world, a)
    made = await submit(world, a, a.requester, [line(item)])
    order_id = uuid.UUID(made.json()["id"])
    database = Database(
        create_engine(world.db.app_url, application_name="tests", use_null_pool=True)
    )
    try:
        async with database.tenant_session(TenantContext(b.tenant)) as session:
            seen = (
                await session.execute(
                    select(ServiceRequestOrder).where(ServiceRequestOrder.id == order_id)
                )
            ).all()
            assert seen == []
            updated = await session.execute(
                update(ServiceRequestOrder)
                .where(ServiceRequestOrder.id == order_id)
                .values(status="closed", closed_at=datetime.now(UTC))
            )
            assert updated.rowcount == 0  # type: ignore[attr-defined]  # CursorResult at runtime
    finally:
        await database.dispose()


async def test_rls_another_tenant_never_inserts_an_order_for_a(world: World) -> None:
    a, b = world.a, world.b
    database = Database(
        create_engine(world.db.app_url, application_name="tests", use_null_pool=True)
    )
    try:
        async with database.tenant_session(TenantContext(b.tenant)) as session:
            session.add(
                ServiceRequestOrder(
                    id=uuid.uuid4(),
                    tenant_id=a.tenant,
                    display_id="ORD-999999",
                    requester_id=a.requester,
                    submitted_by=a.requester,
                    channel="api",
                    source="cart",
                    status="open",
                )
            )
            with pytest.raises(DBAPIError):  # WITH CHECK: a row for tenant A from B's session
                await session.flush()
    finally:
        await database.dispose()


async def test_a_request_never_joins_another_tenants_order(world: World) -> None:
    """The same-tenant key (fk_work_items_order on tenant_id, order_id): even a statement that
    skips RLS can't put B's request into A's order."""
    a, b = world.a, world.b
    theirs = await submit(world, a, a.requester, [line(await an_item(world, a))])
    ours = await submit(world, b, b.requester, [line(await an_item(world, b))])
    assert (theirs.status_code, ours.status_code) == (201, 201), ours.text
    (child,) = await children(world, ours.json()["id"])
    with pytest.raises(asyncpg.ForeignKeyViolationError):
        await world.sql(
            "UPDATE work_items SET order_id = $1 WHERE id = $2",
            uuid.UUID(theirs.json()["id"]),
            child["id"],
        )
