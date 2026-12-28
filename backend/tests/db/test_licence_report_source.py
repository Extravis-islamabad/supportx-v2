"""Software licences in reports (BID-058, PR 2 of lane B's plan; lane A's module).

Run as the reporting role (/reports/run): seats bought, allocated (live allocations only) and
free per title; the cost only in the base currency and only with assets.view_financials; the
keys never reachable; the three ready-made reports run; licence changes reach the licences'
live list so reports refresh.
"""

import uuid
from typing import Any

from app.core.tenancy import TenantContext
from app.modules.analytics.domain.builtin import BUILTIN
from app.modules.assets.service.realtime import ROUTES, SOFTWARE_LIST
from app.shared.events import EventEnvelope
from app.shared.realtime import QUEUE, Channel
from tests.db import test_incidents_api
from tests.db.test_asset_bulk_merge_import_api import _asset
from tests.db.test_cmdb_relationships import _given
from tests.db.test_incidents_api import CONSOLE, Org, World
from tests.db.test_software_licences_api import BASE, _licence, _match, _title, _types

world = test_incidents_api.world  # the incident world fixture, reused


async def _run(
    world: World, org: Org, definition: dict[str, Any], user: uuid.UUID | None = None
) -> Any:  # noqa: ANN401 - httpx response
    return await world.call(
        "POST", "/reports/run", org, user or org.admin,
        json={"definition": definition, "language": "en"}, headers=CONSOLE,
    )  # fmt: skip


async def _installed(world: World, org: Org, title_id: str) -> str:
    """An installation of the title on a fresh asset (by hand)."""
    device = await _asset(world, org, f"Seat {uuid.uuid4().hex[:6]}")
    made = await world.call(
        "POST", f"{BASE}/installations", org, org.admin,
        json={"asset_id": device["id"], "title_id": title_id},
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )  # fmt: skip
    assert made.status_code == 201, made.text
    installation: str = made.json()["id"]
    return installation


async def test_seats_bought_allocated_and_free_by_title(world: World) -> None:
    a = world.a
    title = await _title(world, a)
    volume = (await _types(world, a))["volume"]
    made = await _licence(world, a, title_id=title["id"], licence_type_id=volume["id"], quantity=5)
    assert made.status_code == 201, made.text
    for _ in range(2):
        given = await world.call(
            "POST", f"{BASE}/licences/{made.json()['id']}/allocations", a, a.admin,
            json={"installation_id": await _installed(world, a, title["id"])},
            headers={"Idempotency-Key": str(uuid.uuid4())},
        )  # fmt: skip
        assert given.status_code == 201, given.text
    definition = {
        "entity": "software_licence",
        "group_by": [{"field": "title_id"}],
        "measures": ["seats_bought_total", "seats_allocated_total", "seats_free_total"],
        "filter": {"field": "title_id", "op": "eq", "value": title["id"]},
    }
    ran = await _run(world, a, definition)
    assert ran.status_code == 200, ran.text
    [row] = ran.json()["rows"]
    assert row["values"] == [5, 2, 3]
    assert ran.json()["names"]["title_id"][title["id"]] == title["name"]  # a name, never an ID


async def test_the_cost_counts_the_base_currency_only_and_needs_the_right(world: World) -> None:
    a = world.a
    title = await _title(world, a)
    volume = (await _types(world, a))["volume"]
    settings = await world.call("GET", "/organization/settings", a, a.admin)
    base = settings.json()["base_currency"]
    other = "EUR" if base != "EUR" else "USD"
    for cost, currency in (("100.00", base), ("50.00", base), ("70.00", other)):
        made = await _licence(
            world, a, title_id=title["id"], licence_type_id=volume["id"], quantity=1,
            purchase_cost=cost, currency=currency,
        )  # fmt: skip
        assert made.status_code == 201, made.text
    definition = {
        "entity": "software_licence",
        "measures": ["licence_cost_total", "count"],
        "filter": {"field": "title_id", "op": "eq", "value": title["id"]},
    }
    ran = await _run(world, a, definition)
    assert ran.status_code == 200, ran.text
    assert ran.json()["totals"] == [150.0, 3]  # the other currency's licence is left out
    tag = uuid.uuid4().hex[:6]
    # May read software and run reports, but may not see asset money: the cost is refused
    # because of that right, never for want of reports.view.
    grants = [("software.view", "all"), ("reports.view", "all")]
    await _given(world, a, a.requester, f"Software reader {tag}", grants)
    refused = await _run(world, a, definition, a.requester)
    assert refused.status_code in {403, 422}, refused.text
    assert refused.json()["code"] != "permission_denied" or (
        refused.json()["params"].get("permission") != "reports.view"
    ), refused.text
    counted = await _run(world, a, {**definition, "measures": ["count"]}, a.requester)
    assert counted.status_code == 200, counted.text


async def test_keys_are_never_reachable(world: World) -> None:
    a = world.a
    for field in ("key_count", "keys_sealed", "licence_key_hint", "receipt_key"):
        ran = await _run(
            world, a,
            {"entity": "software_licence", "group_by": [{"field": field}], "measures": ["count"]},
        )  # fmt: skip
        assert ran.status_code == 422, (field, ran.text)


async def test_the_ready_made_licence_reports_run(world: World) -> None:
    a = world.a
    for code in (
        "licences_expiring_90_days",
        "seats_allocated_by_title",
        "licences_by_type_and_kind",
    ):
        report = BUILTIN[code]
        ran = await _run(world, a, report.definition.model_dump(mode="json", by_alias=True))
        assert ran.status_code == 200, (code, ran.text)


async def test_a_licence_change_reaches_the_licences_live_list(world: World) -> None:
    a = world.a
    title = await _title(world, a)
    volume = (await _types(world, a))["volume"]
    made = await _licence(world, a, title_id=title["id"], licence_type_id=volume["id"], quantity=1)
    assert made.status_code == 201, made.text
    changed = await world.call(
        "PATCH", f"{BASE}/licences/{made.json()['id']}", a, a.admin,
        json={"name": "Renamed"}, headers=_match(made.json()["version"]),
    )  # fmt: skip
    assert changed.status_code == 200, changed.text
    [row] = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1 AND aggregate_id = $2"
        " AND event_type = 'assets.software_licence.changed' ORDER BY created_at DESC LIMIT 1",
        a.tenant,
        made.json()["id"],
    )
    envelope = EventEnvelope.model_validate_json(row["envelope"])
    route = next(r for r in ROUTES if envelope.event_type in r.event_types)
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        effects = await route.route(envelope, session)
    channel = Channel(a.tenant, QUEUE, SOFTWARE_LIST.name)
    assert any(p.channel == channel for p in effects.publications)
