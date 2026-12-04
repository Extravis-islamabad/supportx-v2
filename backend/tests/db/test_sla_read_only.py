"""SLA levels while a licence is read-only (D-201 answer 3, ADR-055).

The timers keep measuring and the level still runs and notifies (its event), but its actions
beyond notifications are skipped, each with `read_only_mode`, and the record's history says
"skipped while read-only". A writable tenant's level runs its actions as before.
"""

import json
import uuid
from datetime import timedelta
from typing import Any

import pytest

from app.shared import tenants
from tests.db import test_incidents_api
from tests.db.test_incidents_api import Org, World
from tests.db.test_sla_clock import _events, _p1, _targets
from tests.db.test_sla_timers import _fire_all, _levels, _runs

pytestmark = [pytest.mark.db, pytest.mark.valkey]
world = test_incidents_api.world  # the incident world fixture, reused


async def _breach_with_an_action(world: World, org: Org) -> tuple[dict[str, Any], list[str]]:
    await _levels(
        world,
        org,
        [
            {
                "kind": "resolution",
                "offset_seconds": 0,
                "recipients": [{"kind": "group_head"}],
                "actions": [{"kind": "reassign_group", "target_id": str(org.gb)}],
            }
        ],
    )
    item = await _p1(world, org)
    due = (await _targets(world, item))["resolution:1"]["due_at"]
    fired = await _fire_all(world, org, item, due + timedelta(seconds=5))
    return item, fired


def _history_lines(history: list[dict[str, Any]], field: str) -> list[Any]:
    return [c["new"] for h in history for c in h["changes"] if c["field"] == field]


async def test_a_read_only_tenant_s_level_notifies_but_skips_its_actions(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    a, b = world.a, world.b

    async def state(tenant: uuid.UUID, _session: object) -> tenants.WriteState:
        if tenant == a.tenant:
            return tenants.WriteState(writable=False, state="read_only", reason="suspended")
        return tenants.WriteState(writable=True, state="active")

    monkeypatch.setattr(tenants, "_write_state", [state])

    paused, fired = await _breach_with_an_action(world, a)
    assert "breached:resolution:" in fired  # the clock still measures
    assert "escalated:resolution:1" in fired  # the level still runs
    assert (await world.fresh(a, paused))["group_id"] != str(a.gb)  # its action did not
    runs = await _runs(world, paused)
    assert json.loads(runs["resolution:1"]["outcome"]) == {
        "actions": [{"kind": "reassign_group", "ok": False, "code": "read_only_mode"}]
    }
    assert (await _events(world, paused)).count("sla.target.escalated") == 1  # it notifies
    history = await world.history(a, paused)
    assert _history_lines(history, "sla_escalation") == ["resolution:1"]
    assert _history_lines(history, "sla_actions_skipped") == ["resolution:1"]

    runs_b, fired_b = await _breach_with_an_action(world, b)
    assert "escalated:resolution:1" in fired_b
    assert (await world.fresh(b, runs_b))["group_id"] == str(b.gb)  # writable: the action ran
    assert _history_lines(await world.history(b, runs_b), "sla_actions_skipped") == []
