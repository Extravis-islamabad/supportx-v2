"""A contract's line items and entitlements over HTTP (WP-065 B6, 0286). Real Postgres.

The incident world: org A's admin holds every right; org B is there for isolation. Contracts run
from a month ago to most of a year ahead, so today is inside their term.

- REQ-CON-018 AC1: 12 call-outs a year leave 9 after three incidents are logged against the line.
- REQ-CON-009 AC1: 2 hours logged on a linked incident leave 38 of 40 (work_items' worklog port).
- REQ-CON-009 AC2: at 80 % the owner is told once per line and period, never twice.
- REQ-CON-018 AC2: costs and the lines' total are hidden without contracts.view_costs, and a cost
  sent without it is refused.
- Linking re-checks at write time that the person may open the incident: one out of reach is
  refused exactly like one that doesn't exist (lane C's condition 4).
- The contract's If-Match; a closed contract takes no change; RLS.
"""

import json
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import text

from app.core.tenancy import TenantContext
from app.modules.procurement.service import contract_lines as line_service
from app.shared.events import EventEnvelope
from tests.db import test_incidents_api
from tests.db.test_contracts_api import BASE, _act, _add, _grant, _type, _vendor
from tests.db.test_incidents_api import Org, World, field_codes, problem
from tests.db.test_knowledge_api import _match

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

TODAY = date.today()  # noqa: DTZ011 - the contracts' dates only; the tenant's zone is UTC here


async def _contract(world: World, org: Org) -> dict[str, Any]:
    vendor, support = (
        await _vendor(world, org, f"Vendor {uuid.uuid4().hex[:6]}"),
        await _type(world, org),
    )
    made = await _add(
        world,
        org,
        vendor=vendor,
        type_id=support,
        starts_on=(TODAY - timedelta(days=30)).isoformat(),
        ends_on=(TODAY + timedelta(days=300)).isoformat(),
    )
    assert made.status_code == 201, made.text
    active = await _act(world, org, made.json(), "activate")
    assert active.status_code == 200, active.text
    return dict(active.json())


async def _version(world: World, org: Org, contract_id: str) -> int:
    got = await world.call("GET", f"{BASE}/{contract_id}", org, org.admin)
    return int(got.json()["version"])


async def _line(world: World, org: Org, contract_id: str, **body: Any) -> Any:  # noqa: ANN401 - httpx response, body fields
    user = body.pop("user", org.admin)
    return await world.call(
        "POST",
        f"{BASE}/{contract_id}/lines",
        org,
        user,
        json={"description": "On-site call-outs", **body},
        headers=_match(await _version(world, org, contract_id)),
    )


async def _link(
    world: World,
    org: Org,
    contract_id: str,
    line_id: str,
    work: uuid.UUID,
    user: uuid.UUID | None = None,
) -> Any:  # noqa: ANN401 - httpx response
    return await world.call(
        "POST",
        f"{BASE}/{contract_id}/lines/{line_id}/work",
        org,
        user or org.admin,
        json={"work_item_id": str(work)},
        headers=_match(await _version(world, org, contract_id)),
    )


async def _incident(world: World, org: Org) -> uuid.UUID:
    made: dict[str, Any] = await world.create(org, org.admin)
    return uuid.UUID(made["id"])


async def _worklog(world: World, org: Org, item: uuid.UUID, minutes: int) -> None:
    started = datetime.now(UTC) - timedelta(hours=3)
    await world.sql(
        "INSERT INTO work_item_worklogs (id, tenant_id, work_item_id, owner_id, worklog_type,"
        " started_at, ended_at, minutes) VALUES (gen_random_uuid(), $1, $2, $3, 'fix', $4, $5, $6)",
        org.tenant, item, org.admin, started, started + timedelta(minutes=minutes), minutes,
    )  # fmt: skip


async def test_twelve_call_outs_a_year_leave_nine_after_three(world: World) -> None:  # 018 AC1
    a = world.a
    contract = await _contract(world, a)
    made = await _line(
        world, a, contract["id"], period="per_year", entitlement_unit="call_outs", entitlement=12
    )
    assert made.status_code == 200, made.text
    [line] = made.json()["lines"]
    for _ in range(3):
        linked = await _link(world, a, contract["id"], line["id"], await _incident(world, a))
        assert linked.status_code == 200, linked.text
    [after] = linked.json()["lines"]
    assert (after["usage"]["used"], after["usage"]["remaining"]) == ("3", "9.00")
    assert [w["display_id"][:4] for w in after["work"]] == ["INC-"] * 3


async def test_two_hours_on_a_linked_incident_leave_38_of_40(world: World) -> None:  # 009 AC1
    a = world.a
    contract = await _contract(world, a)
    [line] = (
        await _line(
            world,
            a,
            contract["id"],
            description="Support hours",
            entitlement_unit="hours",
            entitlement=40,
        )
    ).json()["lines"]
    incident = await _incident(world, a)
    await _worklog(world, a, incident, 120)
    linked = await _link(world, a, contract["id"], line["id"], incident)
    [after] = linked.json()["lines"]
    assert (after["usage"]["used"], after["usage"]["remaining"]) == ("2.00", "38.00")


async def test_the_owner_is_told_at_80_percent_once_per_period(world: World) -> None:  # 009 AC2
    a = world.a
    contract = await _contract(world, a)
    [line] = (
        await _line(world, a, contract["id"], entitlement_unit="call_outs", entitlement=5)
    ).json()["lines"]
    for _ in range(5):  # the 4th reaches 80 %, the 5th must not tell again
        await _link(world, a, contract["id"], line["id"], await _incident(world, a))
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        again = await line_service.check_alerts(session, [uuid.UUID(line["id"])])
    assert again == 0  # never twice
    rows = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'procurement.contract.entitlement_low'",
        a.tenant,
    )
    envelopes = [EventEnvelope.model_validate(json.loads(r["envelope"])) for r in rows]
    assert len(envelopes) == 1
    assert set(envelopes[0].payload) == {"contract_id", "line_id", "percent"}  # never a cost
    assert envelopes[0].payload["percent"] == 80


async def test_a_worklog_change_brings_an_hours_line_to_its_alert(world: World) -> None:
    a = world.a
    contract = await _contract(world, a)
    [line] = (
        await _line(world, a, contract["id"], entitlement_unit="hours", entitlement=2)
    ).json()["lines"]
    incident = await _incident(world, a)
    await _link(world, a, contract["id"], line["id"], incident)
    await _worklog(world, a, incident, 100)  # 1.67 of 2 hours: 83 %
    envelope = EventEnvelope.model_validate(
        {
            "event_id": str(uuid.uuid4()),
            "event_type": line_service.PART_CHANGED,
            "schema_version": 2,
            "tenant_id": str(a.tenant),
            "actor": {"type": "user", "id": str(a.admin)},
            "occurred_at": datetime.now(UTC).isoformat(),
            "aggregate_type": "work_item",
            "aggregate_id": str(incident),
            "payload": {"work_item_id": str(incident), "part": "worklog"},
        }
    )
    for _ in range(2):  # a redelivered event tells no one twice
        async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
            await line_service.on_part_changed(envelope, session)
    rows = await world.sql(
        "SELECT count(*) AS n FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'procurement.contract.entitlement_low'",
        a.tenant,
    )
    assert rows[0]["n"] == 1


async def test_lowering_an_entitlement_below_its_use_tells_the_owner(world: World) -> None:
    """A changed entitlement re-arms the alert and checks it at once (lane A's #1073 review)."""
    a = world.a
    contract = await _contract(world, a)
    [line] = (
        await _line(world, a, contract["id"], entitlement_unit="call_outs", entitlement=10)
    ).json()["lines"]
    for _ in range(3):  # 30 %: no notice yet
        await _link(world, a, contract["id"], line["id"], await _incident(world, a))
    count = (
        "SELECT count(*) AS n FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'procurement.contract.entitlement_low'"
    )
    assert (await world.sql(count, a.tenant))[0]["n"] == 0
    changed = await world.call(
        "PUT",
        f"{BASE}/{contract['id']}/lines/{line['id']}",
        a,
        a.admin,
        json={
            "description": "On-site call-outs",
            "entitlement_unit": "call_outs",
            "entitlement": 3,  # 3 of 3 used: past 80 % now, with no new link
        },
        headers=_match(await _version(world, a, contract["id"])),
    )
    assert changed.status_code == 200, changed.text
    assert (await world.sql(count, a.tenant))[0]["n"] == 1


async def test_a_line_takes_no_link_past_what_its_usage_counts(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Usage reads at most USES_PER_LINE links, so one more is refused, never left uncounted."""
    monkeypatch.setattr(line_service, "USES_PER_LINE", 2)
    a = world.a
    contract = await _contract(world, a)
    [line] = (
        await _line(world, a, contract["id"], entitlement_unit="call_outs", entitlement=5)
    ).json()["lines"]
    for _ in range(2):
        ok = await _link(world, a, contract["id"], line["id"], await _incident(world, a))
        assert ok.status_code == 200, ok.text
    full = await _link(world, a, contract["id"], line["id"], await _incident(world, a))
    assert field_codes(full) == {"work_item_id": "contract_line_work_full"}
    assert full.json()["errors"][0]["params"] == {"max": 2}


async def test_costs_need_the_cost_right(world: World) -> None:  # 018 AC2
    a = world.a
    contract = await _contract(world, a)
    await _line(world, a, contract["id"], quantity=2, unit_cost="3000.00")
    seen = (await world.call("GET", f"{BASE}/{contract['id']}/lines", a, a.admin)).json()
    assert (seen["lines"][0]["line_total"], seen["lines_total"]) == ("6000.00", "6000.00")
    await _grant(world, a.tech_a, ["contracts.view", "contracts.edit"])
    hidden = (await world.call("GET", f"{BASE}/{contract['id']}/lines", a, a.tech_a)).json()
    line = hidden["lines"][0]
    assert (line["unit_cost"], line["line_total"], hidden["lines_total"]) == (None, None, None)
    refused = await _line(world, a, contract["id"], user=a.tech_a, unit_cost="1.00")
    assert refused.status_code == 403, refused.text
    allowed = await _line(world, a, contract["id"], user=a.tech_a, description="No price")
    assert allowed.status_code == 200, allowed.text


async def test_work_out_of_reach_is_refused_like_work_that_does_not_exist(world: World) -> None:
    a = world.a
    contract = await _contract(world, a)
    [line] = (
        await _line(world, a, contract["id"], entitlement_unit="call_outs", entitlement=5)
    ).json()["lines"]
    incident = await _incident(world, a)
    await _grant(world, a.tech_b, ["contracts.view", "contracts.edit"])  # no incidents.view
    out_of_reach = await _link(world, a, contract["id"], line["id"], incident, a.tech_b)
    missing = await _link(world, a, contract["id"], line["id"], uuid.uuid4())
    assert (
        field_codes(out_of_reach)
        == field_codes(missing)
        == {"work_item_id": "contract_line_work_not_found"}
    )
    first = await _link(world, a, contract["id"], line["id"], incident)
    assert first.status_code == 200, first.text
    twice = await _link(world, a, contract["id"], line["id"], incident)
    assert field_codes(twice) == {"work_item_id": "contract_line_work_linked"}


async def test_entitlement_rules_and_the_contracts_if_match(world: World) -> None:
    a = world.a
    contract = await _contract(world, a)
    no_unit = await _line(world, a, contract["id"], entitlement=3)
    assert field_codes(no_unit) == {"entitlement": "contract_line_entitlement_without_unit"}
    half = await _line(world, a, contract["id"], entitlement_unit="call_outs", entitlement=1.5)
    assert field_codes(half) == {"entitlement": "contract_line_call_outs_whole"}
    stale = await world.call(
        "POST",
        f"{BASE}/{contract['id']}/lines",
        a,
        a.admin,
        json={"description": "Late"},
        headers=_match(contract["version"] - 1),
    )
    assert stale.status_code == 409, stale.text


async def test_a_canceled_contract_takes_no_line(world: World) -> None:
    a = world.a
    contract = await _contract(world, a)
    canceled = await _act(world, a, contract, "cancel", reason="Vendor gone")
    assert canceled.status_code == 200, canceled.text
    late = await _line(world, a, contract["id"])
    assert problem(late) == (409, "contract_closed")


async def test_another_tenant_sees_and_touches_no_line(world: World) -> None:
    a, b = world.a, world.b
    contract = await _contract(world, a)
    await _line(world, a, contract["id"])
    theirs = await world.call("GET", f"{BASE}/{contract['id']}/lines", b, b.admin)
    assert theirs.status_code == 404
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        assert await session.scalar(text("SELECT count(*) FROM contract_lines")) == 0
        assert await session.scalar(text("SELECT count(*) FROM contract_line_uses")) == 0
