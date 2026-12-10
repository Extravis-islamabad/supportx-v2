"""A request's and a change's own closure codes (QA P4-15, P5-16; seed version 7).

- A new tenant's requests close as fulfilled, withdrawn, …, and its changes as successful,
  backed out, …: never an incident's "fixed" or "workaround".
- A tenant seeded before them is topped up once, on the first read of the type's settings by
  anyone (here a technician opening a request, no administrator involved): the type's codes are
  added; an incident-style code is switched off only while untouched and unused. A request that
  closed as "fixed" keeps that code on, so its label stays.
"""

import json
from typing import Any

import asyncpg

from app.modules.work_items.domain.templates import CHANGE_CLOSURE_CODES, REQUEST_CLOSURE_CODES
from tests.db.test_changes_api import CHG
from tests.db.test_incidents_api import World, world
from tests.db.test_service_requests_api import SR, an_item, raise_request

__all__ = ["world"]  # the fixture, re-used

INCIDENT_STYLE = (
    "fixed",
    "workaround",
    "no_fault_found",
    "duplicate",
    "user_error",
    "confirmed_by_requester",
)


async def _codes(world: World, path: str, user: Any) -> dict[str, bool]:  # noqa: ANN401 - uuid
    got = await world.call("GET", f"{path}/settings", world.a, user)
    assert got.status_code == 200, got.text
    return {v["code"]: v["disabled"] for v in got.json()["closure_codes"]}


async def _topped_up(world: World, kind: str) -> list[dict[str, Any]]:
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        rows = await conn.fetch(
            "SELECT details, actor_type, actor_id FROM audit_entries WHERE tenant_id = $1"
            " AND action = 'work_item.settings_topped_up'",
            world.a.tenant,
        )
    finally:
        await conn.close()
    found = [
        {
            **(json.loads(r["details"]) if isinstance(r["details"], str) else r["details"]),
            "_actor": (r["actor_type"], r["actor_id"]),
        }
        for r in rows
    ]
    return [d for d in found if "closure_codes_added" in d and d["type"] == kind]


async def test_a_new_tenant_s_requests_and_changes_close_with_their_own_codes(
    world: World,
) -> None:
    a = world.a
    requests = await _codes(world, SR, a.admin)
    assert list(requests) == list(REQUEST_CLOSURE_CODES)
    assert not any(requests.values())
    changes = await _codes(world, CHG, a.admin)
    assert list(changes) == list(CHANGE_CLOSURE_CODES)
    assert not any(changes.values())


async def _as_seeded_before_v7(world: World, kind: str) -> None:
    """The type as a tenant seeded before version 7 has it: an incident's closure codes."""
    a = world.a
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        await conn.execute(
            "DELETE FROM work_item_reasons WHERE tenant_id = $1 AND type = $2"
            " AND list = 'closure_code'",
            a.tenant,
            kind,
        )
        for i, code in enumerate(INCIDENT_STYLE):
            await conn.execute(
                "INSERT INTO work_item_reasons (tenant_id, type, list, code, sort_order)"
                " VALUES ($1, $2, 'closure_code', $3, $4)",
                a.tenant,
                kind,
                code,
                i,
            )
        await conn.execute(
            "UPDATE work_item_type_settings SET seed_version = 6"
            " WHERE tenant_id = $1 AND type = $2",
            a.tenant,
            kind,
        )
    finally:
        await conn.close()


async def test_two_first_reads_at_once_top_up_once(world: World) -> None:
    """The coordinator: two first reads together make exactly one top-up and one audit entry."""
    import asyncio  # noqa: PLC0415 - this test only

    a = world.a
    await _codes(world, CHG, a.admin)  # seeds the change settings
    await _as_seeded_before_v7(world, "change")
    first, second = await asyncio.gather(
        world.call("GET", f"{CHG}/settings", a, a.admin),
        world.call("GET", f"{CHG}/settings", a, a.tech_a),
    )
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert len(await _topped_up(world, "change")) == 1
    codes = await _codes(world, CHG, a.admin)
    assert set(CHANGE_CLOSURE_CODES) <= set(codes)


async def test_an_older_tenant_is_topped_up_on_first_use_keeping_a_used_code(
    world: World,
) -> None:
    a = world.a
    catalogue_item = await an_item(world, a)
    made = await raise_request(  # seeds the request settings
        world, a, a.requester, catalog_item_id=catalogue_item["id"], answers={"model": "air"}
    )
    assert made.status_code == 201, made.text
    item = made.json()
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        # What a tenant seeded before version 7 has: an incident's closure codes on requests.
        await conn.execute(
            "DELETE FROM work_item_reasons WHERE tenant_id = $1 AND type = 'service_request'"
            " AND list = 'closure_code'",
            a.tenant,
        )
        for i, code in enumerate(INCIDENT_STYLE):
            await conn.execute(
                "INSERT INTO work_item_reasons (tenant_id, type, list, code, sort_order)"
                " VALUES ($1, 'service_request', 'closure_code', $2, $3)",
                a.tenant,
                code,
                i,
            )
        # A request that already closed as "fixed": its code must stay on (its label stays).
        await conn.execute(
            "UPDATE work_items SET closure_code = 'fixed' WHERE tenant_id = $1 AND id = $2",
            a.tenant,
            item["id"],
        )
        await conn.execute(
            "UPDATE work_item_type_settings SET seed_version = 6"
            " WHERE tenant_id = $1 AND type = 'service_request'",
            a.tenant,
        )
    finally:
        await conn.close()

    # First use, by a technician opening the request: no administrator opens any settings.
    opened = await world.call("GET", f"{SR}/{item['id']}", a, a.tech_a)
    assert opened.status_code in {200, 404}, opened.text  # may not see it; the read still seeds
    codes = await _codes(world, SR, a.tech_a)
    assert set(REQUEST_CLOSURE_CODES) <= set(codes)
    assert not any(codes[c] for c in REQUEST_CLOSURE_CODES)
    assert codes["fixed"] is False  # a request closed with it: kept, so it is still named
    for untouched in ("workaround", "no_fault_found", "user_error"):
        assert codes[untouched] is True, untouched
    assert codes["confirmed_by_requester"] is False  # a request's own: confirmations close with it
    [entry] = await _topped_up(world, "service_request")
    assert sorted(entry["closure_codes_added"]) == sorted(
        set(REQUEST_CLOSURE_CODES) - set(INCIDENT_STYLE)
    )
    assert "fixed" not in entry["closure_codes_disabled"]
    # The system topped the settings up, never the technician whose read set it off (the
    # coordinator: they changed no settings, and the audit must not say they did).
    assert entry["_actor"] == ("system", None)
    # A second read changes nothing.
    assert await _codes(world, SR, a.tech_a) == codes
    assert len(await _topped_up(world, "service_request")) == 1
