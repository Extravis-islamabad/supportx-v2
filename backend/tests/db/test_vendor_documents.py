"""Vendor documents and their expiry reminders over HTTP and in the sweep (item 34 S2; Q2).

The incident world: org A's admin manages vendors; its technicians only read them; requesters
hold no vendor right. Org B is for isolation.

- A document has a type, a reference and dates; the expiry can't be before the issue date; only
  vendors.manage adds, changes or removes one; vendors.view reads them.
- The "Documents expiring" view lists expired and soon-expiring documents of live vendors.
- Each reminder is written once per document, expiry date and lead time: a second sweep (or a
  restart) sends nothing; a longer lead time already passed is recorded as passed over.
- "Today" is the tenant's own day, not the server's (UTC).
- The reminder goes to the vendor manager, else to those who manage vendors, and only to people
  who may read vendors.
- RLS: org B never sees org A's documents or reminders.
"""

import json
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text

from app.core.config import Settings
from app.core.tenancy import TenantContext
from app.modules.procurement.service import document_notifications as notifications
from app.modules.procurement.service import vendor_documents as service
from app.shared.events import EventEnvelope
from tests.db import test_incidents_api
from tests.db.test_incidents_api import Org, World, field_codes, problem
from tests.db.test_knowledge_api import _match, _new

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

BASE = "/procurement/vendors"
SETTINGS = "/organization/settings"


async def _vendor(world: World, org: Org, **body: Any) -> dict[str, Any]:  # noqa: ANN401 - JSON
    made = await world.call(
        "POST", BASE, org, org.admin, json={"name": f"V {uuid.uuid4().hex[:6]}", **body},
        headers=_new(),
    )  # fmt: skip
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _document(
    world: World,
    org: Org,
    vendor: dict[str, Any],
    **body: Any,  # noqa: ANN401 - JSON
) -> Any:  # noqa: ANN401 - httpx response
    return await world.call(
        "POST", f"{BASE}/{vendor['id']}/documents", org, org.admin, json=body, headers=_new()
    )


async def _sweep(world: World, org: Org, today: date) -> int:
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        return await service.remind_due(session, today)


async def _expiring_events(world: World, org: Org, document_id: str) -> list[int]:
    rows = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'procurement.vendor_document.expiring' ORDER BY created_at",
        org.tenant,
    )
    payloads = [json.loads(r["envelope"])["payload"] for r in rows]
    return [p["days"] for p in payloads if p["document_id"] == document_id]


async def test_documents_are_added_checked_changed_and_removed(world: World) -> None:
    a = world.a
    vendor = await _vendor(world, a)
    made = await _document(
        world, a, vendor, document_type="trade_licence", reference="TL-2026-114",
        issued_on="2026-01-01", expires_on="2027-01-01",
    )  # fmt: skip
    assert made.status_code == 201, made.text
    doc = made.json()
    assert (doc["document_type"], doc["expires_on"]) == ("trade_licence", "2027-01-01")
    # The expiry can't come before the issue date; a type is needed.
    backwards = await _document(
        world, a, vendor, document_type="insurance", issued_on="2027-01-01",
        expires_on="2026-01-01",
    )  # fmt: skip
    assert field_codes(backwards) == {"expires_on": "vendor_document_expires_before_issued"}
    # A technician reads documents but can't add one.
    listed = await world.call("GET", f"{BASE}/{vendor['id']}/documents", a, a.tech_a)
    assert [d["id"] for d in listed.json()] == [doc["id"]]
    denied = await world.call(
        "POST", f"{BASE}/{vendor['id']}/documents", a, a.tech_a,
        json={"document_type": "nda"}, headers=_new(),
    )  # fmt: skip
    assert denied.status_code == 403
    changed = await world.call(
        "PATCH", f"{BASE}/{vendor['id']}/documents/{doc['id']}", a, a.admin,
        json={"expires_on": "2027-06-30"}, headers=_match(doc["version"]),
    )  # fmt: skip
    assert changed.status_code == 200, changed.text
    gone = await world.call(
        "DELETE", f"{BASE}/{vendor['id']}/documents/{doc['id']}", a, a.admin,
        headers=_match(changed.json()["version"]),
    )  # fmt: skip
    assert gone.status_code == 204, gone.text
    after = await world.call("GET", f"{BASE}/{vendor['id']}/documents", a, a.tech_a)
    assert after.json() == []


async def test_the_expiring_view_lists_expired_and_soon_expiring_documents(world: World) -> None:
    a = world.a
    vendor = await _vendor(world, a)
    today = datetime.now(UTC).date()
    soon = (await _document(
        world, a, vendor, document_type="insurance", expires_on=str(today + timedelta(days=10))
    )).json()  # fmt: skip
    expired = (await _document(
        world, a, vendor, document_type="nda", expires_on=str(today - timedelta(days=3))
    )).json()  # fmt: skip
    later = (await _document(
        world, a, vendor, document_type="bank_letter", expires_on=str(today + timedelta(days=90))
    )).json()  # fmt: skip
    seen = await world.call("GET", "/procurement/vendor-documents/expiring", a, a.tech_a)
    assert seen.status_code == 200, seen.text
    ids = [d["id"] for d in seen.json()["items"]]
    assert expired["id"] in ids
    assert soon["id"] in ids
    assert later["id"] not in ids
    assert ids.index(expired["id"]) < ids.index(soon["id"])  # the soonest first
    row = next(d for d in seen.json()["items"] if d["id"] == soon["id"])
    assert row["vendor_name"] == vendor["name"]


async def test_each_reminder_is_sent_once_and_a_passed_one_is_noted(world: World) -> None:
    a = world.a
    vendor = await _vendor(world, a, owner_id=str(a.tech_a))
    today = date(2026, 6, 1)
    doc = (await _document(
        world, a, vendor, document_type="insurance", expires_on=str(today + timedelta(days=5))
    )).json()  # fmt: skip
    assert await _sweep(world, a, today) >= 1
    assert await _expiring_events(world, a, doc["id"]) == [7]
    rows = await world.sql(
        "SELECT days, sent FROM vendor_document_reminders"
        " WHERE tenant_id = $1 AND document_id = $2 ORDER BY days",
        a.tenant,
        uuid.UUID(doc["id"]),
    )
    assert [(r["days"], r["sent"]) for r in rows] == [(7, True), (30, False)]
    # Rerun, as after a restart: nothing more is sent.
    await _sweep(world, a, today)
    await _sweep(world, a, today + timedelta(days=1))
    assert await _expiring_events(world, a, doc["id"]) == [7]


async def test_today_is_the_tenants_own_day(world: World) -> None:
    a = world.a
    now = datetime.now(UTC)
    # A zone whose date differs from UTC's right now (one of the two always does).
    zone = next(
        z
        for z in ("Pacific/Kiritimati", "Pacific/Pago_Pago")
        if now.astimezone(ZoneInfo(z)).date() != now.date()
    )
    local_today = now.astimezone(ZoneInfo(zone)).date()
    got = await world.call("GET", SETTINGS, a, a.admin)
    etag = got.headers["etag"]
    before = got.json()["time_zone"]
    saved = await world.call(
        "PATCH", SETTINGS, a, a.admin, json={"time_zone": zone}, headers={"If-Match": etag}
    )
    assert saved.status_code == 200, saved.text
    try:
        vendor = await _vendor(world, a)
        doc = (await _document(
            world, a, vendor, document_type="trade_licence",
            expires_on=str(local_today + timedelta(days=7)),
        )).json()  # fmt: skip
        await service.reminder_sweep(world.app.state.db, Settings())
        # 7 days from the tenant's today: its 7-day reminder (from UTC's it would be 6 or 8).
        assert await _expiring_events(world, a, doc["id"]) == [7]
    finally:
        restored = await world.call(
            "PATCH", SETTINGS, a, a.admin, json={"time_zone": before},
            headers={"If-Match": saved.headers["etag"]},
        )  # fmt: skip
        assert restored.status_code == 200, restored.text


async def test_the_reminder_goes_to_the_manager_else_to_vendor_managers(world: World) -> None:
    a = world.a
    today = date(2026, 6, 1)
    managed = await _vendor(world, a, owner_id=str(a.tech_a))
    unmanaged = await _vendor(world, a)
    docs = []
    for vendor in (managed, unmanaged):
        made = await _document(
            world, a, vendor, document_type="insurance", expires_on=str(today + timedelta(days=7))
        )
        docs.append(made.json())
    await _sweep(world, a, today)
    rows = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'procurement.vendor_document.expiring'",
        a.tenant,
    )
    envelopes = {
        json.loads(r["envelope"])["payload"]["document_id"]: EventEnvelope.model_validate(
            json.loads(r["envelope"])
        )
        for r in rows
    }
    source = notifications.SOURCE
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        first = await source.context(session, notifications.EXPIRING, envelopes[docs[0]["id"]])
        assert first is not None
        assert first.relatives[notifications.MANAGER] == frozenset({a.tech_a})
        assert first.variables["vendor_document.days_left"] == "7"
        second = await source.context(session, notifications.EXPIRING, envelopes[docs[1]["id"]])
        assert second is not None
        assert a.admin in second.relatives[notifications.MANAGER]  # holds vendors.manage
        assert a.tech_a not in second.relatives[notifications.MANAGER]  # reads only
        record = uuid.UUID(docs[0]["id"])
        assert (await source.access(session, a.tech_a, record)).value == "full"
        assert (await source.access(session, a.requester, record)).value == "none"


async def test_vendor_documents_are_isolated_by_rls(world: World) -> None:
    a, b = world.a, world.b
    vendor = await _vendor(world, a)
    doc = (await _document(world, a, vendor, document_type="nda")).json()
    assert problem(await world.call("GET", f"{BASE}/{vendor['id']}/documents", b, b.admin)) == (
        404,
        "vendor_not_found",
    )
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        for table in ("vendor_documents", "vendor_document_reminders"):
            seen = await session.scalar(text(f"SELECT count(*) FROM {table}"))  # noqa: S608 - fixed names
            assert seen == 0
        updated = await session.execute(
            text("UPDATE vendor_documents SET reference = 'x' WHERE id = :d"),
            {"d": uuid.UUID(doc["id"])},
        )
        assert updated.rowcount == 0
