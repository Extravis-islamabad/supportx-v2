"""D-224: an update target with no calendar of its own takes its resolution target's calendar.

Real PostgreSQL. Haider (2026-12-14): "An SLA update target with no calendar of its own uses the
same calendar as its priority's resolution target." The default policy's P1 resolution runs on a
fixed calendar; a P1 update row saved with no source runs its window on that same calendar, which
the window's own target row records (`sla_targets.calendar_id`, shown in an SLA dispute). An
update row with a calendar of its own keeps it.
"""

from typing import Any

import pytest

from tests.db import test_incidents_api
from tests.db.test_incidents_api import CONSOLE, World
from tests.db.test_sla_clock import POLICIES, _p1, _targets

pytestmark = [pytest.mark.db, pytest.mark.valkey]
world = test_incidents_api.world  # the incident world fixture, reused


async def _policy(world: World, update_source: str | None, *, own: bool = False) -> tuple[str, str]:
    """The default policy with P1 resolution on a fixed calendar and a P1 update row."""
    a = world.a
    (default,) = (await world.call("GET", POLICIES, a, a.admin)).json()
    calendars = [c["id"] for c in (await world.call("GET", "/sla/calendars", a, a.admin)).json()]
    calendar, other = calendars[0], calendars[1]  # the tenant's defaults: at least two
    targets: list[dict[str, Any]] = [
        {
            k: t[k]
            for k in ("kind", "priority", "amount", "unit", "source", "fixed_calendar_id")
            if k in t
        }
        for t in default["targets"]
        if not (t["kind"] == "resolution" and t.get("priority") == "p1")
    ]
    targets += [
        {
            "kind": "resolution",
            "priority": "p1",
            "amount": 4,
            "unit": "hours",
            "source": "fixed",
            "fixed_calendar_id": calendar,
        },
        {
            "kind": "update",
            "priority": "p1",
            "amount": 2,
            "unit": "hours",
            "source": update_source,
            "fixed_calendar_id": other if own else None,
        },
    ]
    saved = await world.call(
        "PATCH",
        f"/sla/policies/{default['id']}",
        a,
        a.admin,
        json={"targets": targets},
        headers={**CONSOLE, "If-Match": f'"{default["version"]}"'},
    )
    assert saved.status_code == 200, saved.text
    [update] = [t for t in saved.json()["targets"] if t["kind"] == "update"]
    assert update["source"] == update_source  # stored as saved: null stays "same as resolution"
    return str(calendar), str(other)


async def test_d224_the_update_window_runs_on_the_resolution_calendar(world: World) -> None:
    calendar, _ = await _policy(world, None)
    rows = await _targets(world, await _p1(world, world.a))
    assert str(rows["resolution:1"]["calendar_id"]) == calendar
    assert str(rows["update:1"]["calendar_id"]) == calendar  # recorded on the window itself


async def test_d224_an_update_row_with_its_own_calendar_keeps_it(world: World) -> None:
    calendar, other = await _policy(world, "fixed", own=True)
    rows = await _targets(world, await _p1(world, world.a))
    assert str(rows["resolution:1"]["calendar_id"]) == calendar
    assert str(rows["update:1"]["calendar_id"]) == other


async def test_d224_only_an_update_row_may_follow_resolution(world: World) -> None:
    a = world.a
    (default,) = (await world.call("GET", POLICIES, a, a.admin)).json()
    refused = await world.call(
        "PATCH",
        f"/sla/policies/{default['id']}",
        a,
        a.admin,
        json={
            "targets": [
                {
                    "kind": "resolution",
                    "priority": "p2",
                    "amount": 8,
                    "unit": "hours",
                    "source": None,
                }
            ]
        },
        headers={**CONSOLE, "If-Match": f'"{default["version"]}"'},
    )
    assert refused.status_code == 422, refused.text
    assert "same_as_resolution_update_only" in refused.text
