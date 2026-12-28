"""Licence expiry reminders and renewal (WP-065 L6; REQ-SAM-019; 0282). Real Postgres.

Reminders at 60, 30 and 7 days to the licence's owner, once each (AC1), through the one
notification engine; a licence with no owner reaches the software managers instead (the
coordinator, 12-21). A renewal moves the date on and the history keeps the previous one (AC2);
L5's compliance counts a lapsed licence again once it is renewed (the coordinator, 12-21).
"""

import json
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select

from app.core.tenancy import TenantContext
from app.modules.assets.infra.models import SoftwareLicenceReminder
from app.modules.assets.service import licence_expiry, licence_notifications
from app.shared.events import EventEnvelope
from app.shared.notifications.ports import DAYS_LABEL, LabelRef
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import CONSOLE, Org, World, field_codes, problem
from tests.db.test_software_installations_api import _asset, _install
from tests.db.test_software_licences_api import _licence, _title, _types

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world"]  # the fixtures, re-used

BASE = "/software"
TODAY = date(2027, 1, 1)


async def _dated(world: World, org: Org, expires_on: date, **body: Any) -> dict[str, Any]:  # noqa: ANN401 - JSON
    title = (await _title(world, org))["id"]
    volume = (await _types(world, org))["volume"]["id"]
    made = await _licence(
        world, org, title_id=title, licence_type_id=volume, quantity=5,
        expires_on=expires_on.isoformat(), **body,
    )  # fmt: skip
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _sweep(world: World, org: Org, today: date) -> int:
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        return await licence_expiry.remind_expiring(session, today)


async def _due(world: World, org: Org, licence_id: str) -> list[int]:
    rows = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'assets.software_licence.expiry_due' ORDER BY created_at",
        org.tenant,
    )
    payloads = [json.loads(r["envelope"])["payload"] for r in rows]
    return [p["days"] for p in payloads if p["licence_id"] == licence_id]


async def _envelope(world: World, org: Org, licence_id: str) -> EventEnvelope:
    rows = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'assets.software_licence.expiry_due' ORDER BY created_at",
        org.tenant,
    )
    found = [
        EventEnvelope.model_validate(json.loads(r["envelope"]))
        for r in rows
        if json.loads(r["envelope"])["payload"]["licence_id"] == licence_id
    ]
    return found[-1]


async def _renew(world: World, org: Org, row: dict[str, Any], **body: Any) -> Any:  # noqa: ANN401 - httpx response
    return await world.call(
        "POST", f"{BASE}/licences/{row['id']}/renew", org, org.admin, json=body,
        headers={"If-Match": f'"{row["version"]}"', **CONSOLE},
    )  # fmt: skip


async def test_reminders_go_once_at_each_lead_time_and_never_flood(world: World) -> None:
    """AC1: 60, 30 and 7 days; a licence met 20 days out gets its 30-day reminder only."""
    a = world.a
    expires = TODAY + timedelta(days=20)
    row = await _dated(world, a, expires, owner_id=str(a.admin))
    await _sweep(world, a, TODAY)
    await _sweep(world, a, TODAY)  # a rerun the same day sends nothing twice
    assert await _due(world, a, row["id"]) == [30]
    chips = await world.call("GET", f"{BASE}/licences/{row['id']}/reminders", a, a.tech_a)
    assert chips.status_code == 200, chips.text
    assert chips.json() == [{"days": 60, "sent": False}, {"days": 30, "sent": True}]
    await _sweep(world, a, expires - timedelta(days=7))
    await _sweep(world, a, expires - timedelta(days=2))
    assert await _due(world, a, row["id"]) == [30, 7]
    await _sweep(world, a, expires + timedelta(days=1))  # lapsed: nothing more
    assert await _due(world, a, row["id"]) == [30, 7]


async def test_the_owner_hears_it_and_without_one_the_software_managers_do(world: World) -> None:
    """Never skipped for want of an owner (the coordinator, 12-21); never the cost or a key."""
    a = world.a
    owned = await _dated(world, a, TODAY + timedelta(days=7), owner_id=str(a.tech_a))
    orphan = await _dated(world, a, TODAY + timedelta(days=7))
    await _sweep(world, a, TODAY)
    source = licence_notifications.SOURCE
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        envelope = await _envelope(world, a, owned["id"])
        assert source.events_for(envelope) == (licence_notifications.EXPIRY_DUE,)
        context = await source.context(session, licence_notifications.EXPIRY_DUE, envelope)
        assert context is not None
        assert context.relatives[licence_notifications.OWNER] == frozenset({a.tech_a})
        # Words per language, never a bare number beside a fixed word (plurals: #1056 review).
        assert context.variables["software_licence.days_left"] == LabelRef(
            "notice.software_licence.days_7"
        )
        assert context.variables["software_licence.days_left_text"] == LabelRef(DAYS_LABEL, count=7)
        # A calendar day, never shifted by a reader's zone (the variable's form only changed).
        assert context.variables["software_licence.expires_on"] == TODAY + timedelta(days=7)
        assert context.link == f"/software?tab=licences&licence={owned['id']}"
        assert not {"cost", "purchase_cost", "keys"} & set(context.variables)
        orphaned = await source.context(
            session, licence_notifications.EXPIRY_DUE, await _envelope(world, a, orphan["id"])
        )
        assert orphaned is not None
        managers = orphaned.relatives[licence_notifications.OWNER]
        assert a.admin in managers  # the tenant admin manages software
        assert a.requester not in managers
        record = uuid.UUID(owned["id"])
        assert (await source.access(session, a.tech_a, record)).value == "full"
        assert (await source.access(session, a.requester, record)).value == "none"


async def test_a_renewal_moves_the_date_on_keeps_the_old_one_and_reminds_afresh(
    world: World,
) -> None:
    """AC2: the history keeps the previous period; the new one is reminded again."""
    a = world.a
    expires = TODAY + timedelta(days=7)
    row = await _dated(world, a, expires, renewal="annual", owner_id=str(a.admin))
    await _sweep(world, a, TODAY)
    assert await _due(world, a, row["id"]) == [7]
    early = await _renew(world, a, row, expires_on=expires.isoformat())
    assert field_codes(early) == {"expires_on": "software_licence_renew_not_later"}
    renewed = await _renew(world, a, row)  # one renewal period on: annual
    assert renewed.status_code == 200, renewed.text
    assert renewed.json()["expires_on"] == (expires.replace(year=expires.year + 1)).isoformat()
    stale = await _renew(world, a, row)  # the version read before the renewal
    assert problem(stale)[0] == 409
    history = await world.sql(
        "SELECT old_value::text AS old, new_value::text AS new FROM field_changes"
        " WHERE tenant_id = $1 AND record_id = $2 AND field = 'expires_on'",
        a.tenant,
        uuid.UUID(row["id"]),
    )
    changes = [(h["old"] and json.loads(h["old"]), json.loads(h["new"])) for h in history]
    assert (expires.isoformat(), renewed.json()["expires_on"]) in changes  # the old one kept
    later = date.fromisoformat(renewed.json()["expires_on"])
    await _sweep(world, a, later - timedelta(days=60))
    assert await _due(world, a, row["id"]) == [7, 60]  # the new period, afresh
    unset = await _dated(world, a, TODAY + timedelta(days=30))  # no renewal period
    assert field_codes(await _renew(world, a, unset)) == {
        "expires_on": "software_licence_renew_date_required"
    }


async def test_a_lapsed_licence_counts_again_in_compliance_once_renewed(world: World) -> None:
    """The coordinator's condition 3 on L6: L5's "in force" reads the renewed date."""
    a = world.a
    today = datetime.now(UTC).date()  # compliance reads the tenant's today (UTC here)
    row = await _dated(world, a, today - timedelta(days=2), renewal="annual")
    title = row["title_id"]
    await _install(world, a, (await _asset(world, a))["id"], title)

    async def allowed() -> int:
        found = await world.call(
            "GET", f"{BASE}/titles/{title}/compliance", a, a.tech_a
        )  # fmt: skip
        assert found.status_code == 200, found.text
        return int(found.json()["allowed"])

    assert await allowed() == 0  # lapsed: not in force
    renewed = await _renew(world, a, row, expires_on=(today + timedelta(days=365)).isoformat())
    assert renewed.status_code == 200, renewed.text
    assert await allowed() == 5  # in force again at once


async def test_reminders_are_isolated_per_tenant(world: World) -> None:
    a, b = world.a, world.b
    row = await _dated(world, a, TODAY + timedelta(days=7), owner_id=str(a.admin))
    await _sweep(world, a, TODAY)
    theirs = await world.call("GET", f"{BASE}/licences/{row['id']}/reminders", b, b.admin)
    assert theirs.status_code == 404, theirs.text
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        seen = await session.scalar(
            select(func.count())
            .select_from(SoftwareLicenceReminder)
            .where(SoftwareLicenceReminder.licence_id == uuid.UUID(row["id"]))
        )
    assert seen == 0
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        mine = await session.scalar(
            select(func.count())
            .select_from(SoftwareLicenceReminder)
            .where(SoftwareLicenceReminder.licence_id == uuid.UUID(row["id"]))
        )
    assert mine == 3  # 7 sent; 60 and 30 passed over
