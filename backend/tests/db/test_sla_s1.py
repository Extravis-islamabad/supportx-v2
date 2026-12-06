"""WP-048a S1 (0229): SLA by site, breach reasons, the escalation-message switch. Real Postgres.

- REQ-SLA-007 (SLA side): a site with its own policies gets them first (AC1), a copy is
  independent of later tenant-wide changes (AC2), a tenant-wide site has none of its own (AC3).
- REQ-SLA-021: with the setting on, a breached incident resolves only with a reason (AC1); a
  disabled reason cannot be chosen but stays on records (AC2); the reason is on the record (AC3).
- REQ-SLA-026: paused messages with a reason and an end, never open-ended, ended on time (AC2),
  audited with the reason (AC3).
"""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.core.tenancy import TenantContext
from app.modules.sla.service import breach
from tests.db import test_incidents_api
from tests.db.test_incidents_api import CONSOLE, Org, World, field_codes

pytestmark = [pytest.mark.db, pytest.mark.valkey]

world = test_incidents_api.world  # the incident world fixture, reused

POLICIES = "/sla/record-types/incident/policies"


def _new() -> dict[str, str]:
    return {**CONSOLE, "Idempotency-Key": str(uuid.uuid4())}


def _match(version: int) -> dict[str, str]:
    return {**CONSOLE, "If-Match": f'"{version}"'}


async def _policy(world: World, org: Org, name: str, **extra: Any) -> dict[str, Any]:  # noqa: ANN401 - JSON
    body = {
        "name": name,
        "targets": [
            {"kind": "first_response", "priority": None, "amount": 10, "unit": "minutes"},
            {"kind": "resolution", "priority": None, "amount": 2},
        ],
        **extra,
    }
    made = await world.call("POST", POLICIES, org, org.admin, json=body, headers=_new())
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _site_mode(world: World, org: Org, site: uuid.UUID, mode: str) -> dict[str, Any]:
    current = await world.call("GET", f"/sla/sites/{site}", org, org.admin)
    put = await world.call(
        "PUT",
        f"/sla/sites/{site}",
        org,
        org.admin,
        json={"mode": mode},
        headers=_match(current.json()["version"]),
    )
    assert put.status_code == 200, put.text
    return dict(put.json())


async def _policy_of(world: World, org: Org, item: dict[str, Any]) -> str | None:
    panel = await world.call("GET", f"/incidents/{item['id']}/sla", org, org.admin)
    found: str | None = panel.json()["policy_id"]
    return found


async def test_req_sla_007_ac1_a_site_with_its_own_policy_gets_it_others_tenant_wide(
    world: World,
) -> None:
    a = world.a
    riyadh = await _policy(world, a, f"Riyadh {uuid.uuid4().hex[:4]}", site_ids=[str(a.s1)])
    assert riyadh["site_ids"] == [str(a.s1)]
    await _site_mode(world, a, a.s1, "own")
    at_riyadh = await world.create(a, a.admin, site_id=str(a.s1))
    elsewhere = await world.create(a, a.admin, site_id=str(a.s2))
    assert await _policy_of(world, a, at_riyadh) == riyadh["id"]
    assert await _policy_of(world, a, elsewhere) != riyadh["id"]  # never another site's


async def test_req_sla_007_ac2_a_copy_is_independent_of_later_tenant_wide_changes(
    world: World,
) -> None:
    a = world.a
    tag = uuid.uuid4().hex[:4]
    tenant_wide = await _policy(world, a, f"Gold {tag}")
    copied = await _site_mode(world, a, a.s2, "copy")
    assert copied["mode"] == "copy"
    assert copied["own_policies"] >= 1
    listed = (await world.call("GET", POLICIES, a, a.admin)).json()
    copy = next(p for p in listed if p["site_ids"] == [str(a.s2)] and tag in p["name"])
    renamed = await world.call(
        "PATCH",
        f"/sla/policies/{tenant_wide['id']}",
        a,
        a.admin,
        json={"name": f"Platinum {tag}"},
        headers=_match(tenant_wide["version"]),
    )
    assert renamed.status_code == 200, renamed.text
    again = next(
        p for p in (await world.call("GET", POLICIES, a, a.admin)).json() if p["id"] == copy["id"]
    )
    assert again["name"] == copy["name"]  # the copy kept its own name (AC2)


async def test_req_sla_007_ac3_a_tenant_wide_site_has_none_of_its_own(world: World) -> None:
    a = world.a
    site = await world.call("GET", f"/sla/sites/{uuid.uuid4()}", a, a.admin)
    assert (site.json()["mode"], site.json()["version"]) == ("tenant", 0)
    unknown = await world.call(
        "PUT", f"/sla/sites/{uuid.uuid4()}", a, a.admin, json={"mode": "own"}, headers=_match(0)
    )
    assert field_codes(unknown) == {"site_id": "unknown_site"}


async def test_req_sla_021_a_breached_incident_resolves_only_with_a_reason(world: World) -> None:
    a = world.a
    reason = await world.call(
        "POST",
        "/sla/breach-reasons",
        a,
        a.admin,
        json={"labels": {"en": "Waiting on vendor", "ar": "بانتظار المورد"}},
        headers=_new(),
    )
    assert reason.status_code == 201, reason.text
    settings = await world.call("GET", "/sla/settings", a, a.admin)
    turned = await world.call(
        "PATCH",
        "/sla/settings",
        a,
        a.admin,
        json={"ask_breach_reason": True},
        headers=_match(settings.json()["version"]),
    )
    assert turned.status_code == 200, turned.text
    item = await world.create(a, a.admin, technician_id=str(a.tech_a))
    await world.sql(
        "UPDATE work_items SET resolution_breached = true WHERE id = $1", uuid.UUID(item["id"])
    )
    refused = await world.act(a, a.admin, item, "resolve")
    assert field_codes(refused) == {"sla_breach_reason": "breach_reason_required"}  # AC1
    given = await world.call(
        "PUT",
        f"/incidents/{item['id']}/sla/breach-reason",
        a,
        a.admin,
        json={"reason_id": reason.json()["id"]},
        headers=CONSOLE,
    )
    assert given.status_code == 204, given.text
    mirrored = await world.sql(
        "SELECT sla_breach_reason_id FROM work_items WHERE id = $1", uuid.UUID(item["id"])
    )
    assert str(mirrored[0]["sla_breach_reason_id"]) == reason.json()["id"]  # AC3
    fresh = await world.get(a, a.admin, item)
    resolved = await world.act(a, a.admin, fresh.json(), "resolve")
    assert resolved.status_code == 200, resolved.text
    # AC2: disabled, it cannot be chosen any more, and the record keeps it.
    # (Another stays offered: the last one can't be disabled while reasons are asked for.)
    spare = await world.call(
        "POST",
        "/sla/breach-reasons",
        a,
        a.admin,
        json={"labels": {"en": "Capacity"}},
        headers=_new(),
    )
    assert spare.status_code == 201, spare.text
    off = await world.call(
        "PATCH",
        f"/sla/breach-reasons/{reason.json()['id']}",
        a,
        a.admin,
        json={"enabled": False},
        headers=_match(reason.json()["version"]),
    )
    assert off.status_code == 200, off.text
    other = await world.create(a, a.admin)
    refused_choice = await world.call(
        "PUT",
        f"/incidents/{other['id']}/sla/breach-reason",
        a,
        a.admin,
        json={"reason_id": reason.json()["id"]},
        headers=CONSOLE,
    )
    assert field_codes(refused_choice) == {"reason_id": "invalid_choice"}
    kept = await world.sql(
        "SELECT sla_breach_reason_id FROM work_items WHERE id = $1", uuid.UUID(item["id"])
    )
    assert str(kept[0]["sla_breach_reason_id"]) == reason.json()["id"]


async def test_req_sla_026_messages_pause_with_a_reason_and_an_end_and_resume_on_time(
    world: World,
) -> None:
    a = world.a
    current = (await world.call("GET", "/sla/settings", a, a.admin)).json()
    open_ended = await world.call(
        "PATCH",
        "/sla/settings",
        a,
        a.admin,
        json={"escalations_paused_until": None, "escalations_pause_reason": None},
        headers=_match(current["version"]),
    )
    assert open_ended.status_code == 200, open_ended.text
    current = open_ended.json()
    no_reason = await world.call(
        "PATCH",
        "/sla/settings",
        a,
        a.admin,
        json={"escalations_paused_until": (datetime.now(UTC) + timedelta(hours=2)).isoformat()},
        headers=_match(current["version"]),
    )
    assert field_codes(no_reason) == {"escalations_pause_reason": "required"}
    until = datetime.now(UTC) + timedelta(hours=2)
    paused = await world.call(
        "PATCH",
        "/sla/settings",
        a,
        a.admin,
        json={
            "escalations_paused_until": until.isoformat(),
            "escalations_pause_reason": "Migration",
        },
        headers=_match(current["version"]),
    )
    assert paused.status_code == 200, paused.text
    database = world.app.state.db
    async with database.tenant_session(TenantContext(a.tenant)) as session:
        assert await breach.escalations_paused(session, datetime.now(UTC)) is True
        assert (
            await breach.escalations_paused(session, until + timedelta(seconds=1)) is False
        )  # AC2
    audited = await world.sql(
        "SELECT details FROM audit_entries WHERE tenant_id = $1"
        " AND action = 'sla.tenant_settings_changed' ORDER BY occurred_at DESC LIMIT 1",
        a.tenant,
    )
    assert "Migration" in str(audited[0]["details"])  # AC3: with the reason


async def test_asking_needs_an_enabled_reason_and_each_change_writes_its_event(
    world: World,
) -> None:
    """Lane C's #747 review: asking with nothing to choose would block every breached resolve;
    the changes reach open screens through their events (rules b and c)."""
    b = world.b  # no reasons yet in this org
    current = (await world.call("GET", "/sla/settings", b, b.admin)).json()
    refused = await world.call(
        "PATCH",
        "/sla/settings",
        b,
        b.admin,
        json={"ask_breach_reason": True},
        headers=_match(current["version"]),
    )
    assert field_codes(refused) == {"ask_breach_reason": "no_breach_reasons"}
    reason = await world.call(
        "POST",
        "/sla/breach-reasons",
        b,
        b.admin,
        json={"labels": {"en": "Capacity"}},
        headers=_new(),
    )
    assert reason.status_code == 201, reason.text
    asked = await world.call(
        "PATCH",
        "/sla/settings",
        b,
        b.admin,
        json={"ask_breach_reason": True},
        headers=_match(current["version"]),
    )
    assert asked.status_code == 200, asked.text
    last = await world.call(
        "PATCH",
        f"/sla/breach-reasons/{reason.json()['id']}",
        b,
        b.admin,
        json={"enabled": False},
        headers=_match(reason.json()["version"]),
    )
    assert field_codes(last) == {"enabled": "last_breach_reason"}
    events = await world.sql(
        "SELECT event_type FROM outbox_events WHERE tenant_id = $1 AND event_type IN"
        " ('sla.breach_reason.saved', 'sla.tenant_settings.saved')",
        b.tenant,
    )
    assert {e["event_type"] for e in events} == {
        "sla.breach_reason.saved",
        "sla.tenant_settings.saved",
    }
