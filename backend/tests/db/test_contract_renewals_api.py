"""Contract renewal reminders and renewals (WP-065 B4; REQ-CON-006..008, D-230). Real Postgres.

The incident world, as tests/db/test_contracts_api.py (whose helpers it reuses): org A's admin
holds every right; technicians read contracts but not their cost.
"""

import json
import uuid
from datetime import date, timedelta
from typing import Any

import pytest

from app.core.tenancy import TenantContext
from app.modules.procurement.service import contracts as service
from app.modules.procurement.service import notifications
from app.shared.events import EventEnvelope
from app.shared.notifications.ports import DAYS_LABEL, LabelRef
from tests.db import test_incidents_api
from tests.db.test_contracts_api import _act, _add, _type, _vendor
from tests.db.test_incidents_api import World, field_codes, problem
from tests.db.test_knowledge_api import _match

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

BASE = "/procurement/contracts"
TODAY = date(2027, 1, 1)


async def _active(world: World, ends_on: date, **body: Any) -> dict[str, Any]:  # noqa: ANN401 - JSON
    a = world.a
    vendor, kind = await _vendor(world, a, f"Cisco {uuid.uuid4().hex[:6]}"), await _type(world, a)
    made = await _add(
        world, a, vendor=vendor, type_id=kind, starts_on="2026-01-01",
        ends_on=ends_on.isoformat(), **body,
    )  # fmt: skip
    assert made.status_code == 201, made.text
    activated = await _act(world, a, made.json(), "activate")
    assert activated.status_code == 200, activated.text
    return dict(activated.json())


async def _sweep(world: World, today: date) -> tuple[int, int, int]:
    async with world.app.state.db.tenant_session(TenantContext(world.a.tenant)) as session:
        renewed = await service.auto_renew_due(session, today)
        expired = await service.expire_due(session, today)
        reminded = await service.remind_due(session, today)
    return renewed, expired, reminded


async def _read(world: World, contract: dict[str, Any]) -> dict[str, Any]:
    got = await world.call("GET", f"{BASE}/{contract['id']}", world.a, world.a.admin)
    assert got.status_code == 200, got.text
    return dict(got.json())


async def _due_events(world: World, contract_id: str) -> list[int]:
    rows = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'procurement.contract.renewal_due' ORDER BY created_at",
        world.a.tenant,
    )
    payloads = [json.loads(r["envelope"])["payload"] for r in rows]
    return [p["days"] for p in payloads if p["contract_id"] == contract_id]


async def test_reminder_settings_have_a_default_and_rules(world: World) -> None:
    a = world.a
    contract = await _active(world, TODAY + timedelta(days=200))
    assert (contract["reminder_days"], contract["reminder_days_default"]) == ([90, 60, 30, 7], True)
    changed = await world.call(
        "PATCH", f"{BASE}/{contract['id']}", a, a.admin,
        json={"reminder_days": [7, 30], "notify_ids": [str(a.tech_a)]},
        headers=_match(contract["version"]),
    )  # fmt: skip
    assert changed.status_code == 200, changed.text
    assert (changed.json()["reminder_days"], changed.json()["reminder_days_default"]) == (
        [30, 7],
        False,
    )
    version = changed.json()["version"]
    for body, field, code in (
        ({"reminder_days": [30, 30]}, "reminder_days", "contract_reminder_days_repeat"),
        ({"reminder_days": [0]}, "reminder_days", "contract_reminder_days_range"),
        ({"auto_renew": True}, "renew_months", "required"),
        ({"notify_ids": [str(uuid.uuid4())]}, "notify_ids", "unknown_value"),
    ):
        refused = await world.call(
            "PATCH", f"{BASE}/{contract['id']}", a, a.admin, json=body, headers=_match(version)
        )
        assert field_codes(refused) == {field: code}, (body, refused.text)
    vendor, kind = await _vendor(world, a, "Open ended"), await _type(world, a)
    open_ended = await _add(
        world, a, vendor=vendor, type_id=kind, term="open", ends_on=None,
        auto_renew=True, renew_months=12,
    )  # fmt: skip
    assert field_codes(open_ended) == {"auto_renew": "contract_auto_renew_fixed_only"}


async def test_reminders_are_sent_once_and_never_flood(world: World) -> None:
    """REQ-CON-006 AC1: one at each lead time. A contract met 20 days before its end gets its
    30-day reminder only (90 and 60 passed over); a rerun sends nothing twice."""
    ends = TODAY + timedelta(days=20)
    contract = await _active(world, ends)
    await _sweep(world, TODAY)
    await _sweep(world, TODAY)  # a rerun the same day
    assert await _due_events(world, contract["id"]) == [30]
    assert (await _read(world, contract))["reminders"] == {"90": False, "60": False, "30": True}
    await _sweep(world, ends - timedelta(days=7))
    assert await _due_events(world, contract["id"]) == [30, 7]
    await _sweep(world, ends - timedelta(days=3))
    assert await _due_events(world, contract["id"]) == [30, 7]


async def test_renewing_makes_a_new_period_that_keeps_the_covered_items(world: World) -> None:
    """REQ-CON-007 AC1, AC2; AC3 of 006: a renewed period gets no more reminders."""
    a = world.a
    ends = TODAY + timedelta(days=40)
    contract = await _active(world, ends, cost="1000.00")
    asset = uuid.uuid4()
    await world.sql(
        "INSERT INTO contract_items (tenant_id, id, contract_id, kind, item_id)"
        " VALUES ($1, $2, $3, 'asset', $4)",
        a.tenant,
        uuid.uuid4(),
        uuid.UUID(contract["id"]),
        asset,
    )
    next_end = (ends + timedelta(days=365)).isoformat()
    renewed = await world.call(
        "POST", f"{BASE}/{contract['id']}/renew", a, a.admin,
        json={"ends_on": next_end, "cost": "1200.00"}, headers=_match(contract["version"]),
    )  # fmt: skip
    assert renewed.status_code == 201, renewed.text
    new = renewed.json()
    assert (new["status"], new["renewed_from_id"], new["cost"]) == (
        "active",
        contract["id"],
        "1200.00",
    )
    assert new["starts_on"] == (ends + timedelta(days=1)).isoformat()
    assert (await _read(world, contract))["status"] == "renewed"
    items = await world.sql(
        "SELECT item_id FROM contract_items WHERE tenant_id = $1 AND contract_id = $2",
        a.tenant,
        uuid.UUID(new["id"]),
    )
    assert [r["item_id"] for r in items] == [asset]
    chain = await world.call("GET", f"{BASE}/{new['id']}/renewals", a, a.tech_a)
    assert [c["id"] for c in chain.json()] == [contract["id"], new["id"]]
    assert all("cost" not in c for c in chain.json())  # D-164 in the renewals too
    await _sweep(world, ends - timedelta(days=10))
    assert await _due_events(world, contract["id"]) == []  # renewed: no reminders
    again = await world.call(
        "POST", f"{BASE}/{contract['id']}/renew", a, a.admin,
        json={"ends_on": next_end}, headers=_match((await _read(world, contract))["version"]),
    )  # fmt: skip
    assert problem(again) == (409, "contract_cannot_renew")
    tech = await world.call(
        "POST", f"{BASE}/{new['id']}/renew", a, a.tech_a,
        json={"ends_on": next_end}, headers=_match(new["version"]),
    )  # fmt: skip
    assert problem(tech)[0] == 403


async def test_an_auto_renewing_contract_renews_itself_and_off_stops_it(world: World) -> None:
    """REQ-CON-008 AC1: a new 12-month period the day after its end, recorded as automatic;
    AC2: switched off before the end, it expires instead."""
    a = world.a
    ends = TODAY - timedelta(days=1)
    contract = await _active(world, ends, auto_renew=True, renew_months=12)
    renewed, _, _ = await _sweep(world, TODAY)
    assert renewed >= 1
    old = await _read(world, contract)
    assert old["status"] == "renewed"
    new = await world.sql(
        "SELECT id, starts_on, ends_on, status FROM contracts WHERE tenant_id = $1"
        " AND renewed_from_id = $2",
        a.tenant,
        uuid.UUID(contract["id"]),
    )
    assert (new[0]["starts_on"], new[0]["ends_on"], new[0]["status"]) == (
        TODAY,
        date(2027, 12, 31),
        "active",
    )
    history = await world.sql(
        "SELECT source FROM field_changes WHERE tenant_id = $1 AND record_id = $2"
        " AND kind = 'created'",
        a.tenant,
        new[0]["id"],
    )
    assert {r["source"] for r in history} == {"system"}
    stopped = await _active(world, ends, auto_renew=True, renew_months=12)
    off = await world.call(
        "PATCH", f"{BASE}/{stopped['id']}", a, a.admin,
        json={"auto_renew": False}, headers=_match(stopped["version"]),
    )  # fmt: skip
    assert off.status_code == 200, off.text
    await _sweep(world, TODAY)
    assert (await _read(world, stopped))["status"] == "expired"


async def test_reminders_go_to_the_owner_and_named_people_who_read_contracts(
    world: World,
) -> None:
    a = world.a
    contract = await _active(world, TODAY + timedelta(days=5), notify_ids=[str(a.tech_b)])
    await _sweep(world, TODAY)
    rows = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'procurement.contract.renewal_due' ORDER BY created_at DESC LIMIT 1",
        a.tenant,
    )
    envelope = EventEnvelope.model_validate(json.loads(rows[0]["envelope"]))
    source = notifications.SOURCE
    assert source.events_for(envelope) == (notifications.RENEWAL_DUE,)
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        context = await source.context(session, notifications.RENEWAL_DUE, envelope)
        assert context is not None
        assert context.relatives[notifications.OWNER] == frozenset({a.admin})
        assert context.relatives[notifications.NAMED] == frozenset({a.tech_b})
        # The bare number as before; the words with their plural form beside it; the end date
        # as a calendar day (no zone).
        assert context.variables["contract.days_left"] == "7"
        assert context.variables["contract.days_left_text"] == LabelRef(DAYS_LABEL, count=7)
        assert context.variables["contract.ends_on"] == TODAY + timedelta(days=5)
        assert "cost" not in json.dumps({k: str(v) for k, v in context.variables.items()})
        assert (await source.access(session, a.tech_b, contract_id_of(contract))).value == "full"
        assert (await source.access(session, a.requester, contract_id_of(contract))).value == (
            "none"
        )


def contract_id_of(contract: dict[str, Any]) -> uuid.UUID:
    return uuid.UUID(contract["id"])


async def test_every_contract_is_swept_however_many(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lane A's #970 review: the sweeps page through every contract due, never a fixed first
    batch (a contract past it would have its reminders passed over unsent)."""
    monkeypatch.setattr(service, "SWEEP_BATCH", 2)
    ends = TODAY + timedelta(days=6)
    made = [await _active(world, ends) for _ in range(3)]
    await _sweep(world, TODAY)
    for contract in made:
        assert await _due_events(world, contract["id"]) == [7]
    gone = [await _active(world, TODAY - timedelta(days=1)) for _ in range(3)]
    await _sweep(world, TODAY)
    assert {(await _read(world, c))["status"] for c in gone} == {"expired"}
