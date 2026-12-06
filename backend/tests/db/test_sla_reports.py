"""SLA reports (REQ-RPT-016) on the SLA result fields (REQ-SLA-039), through the built-ins.

- AC1: resolution compliance by group matches the met and breached counts in the records.
- AC2: "approaching breach" holds exactly the open records past their warning threshold.
- AC3: an incident breached and then reopened counts once as breached.

The incident world of tests/db/test_incidents_api.py. Each test has a group of its own, makes its
own incidents and sets their SLA results directly (the SLA engine's tests cover how they are
reached); the built-in definitions run as shipped.
"""

import json
import uuid
from typing import Any

from app.modules.analytics.domain.builtin import BUILTIN
from tests.db import test_incidents_api
from tests.db.test_incidents_api import BASE, World, unit
from tests.db.test_reports_api import by_key, ran

world = test_incidents_api.world  # the incident world fixture, reused

RESOLVED = {"status_category": "resolved"}


def _definition(code: str) -> dict[str, Any]:
    found = BUILTIN[code].definition.model_dump(mode="json", exclude_none=True, by_alias=True)
    found.pop("entity", None)
    return found


async def _group(world: World) -> uuid.UUID:
    return await unit(world, world.a, "groups", f"SLA {uuid.uuid4().hex[:6]}", [])


async def _incident(world: World, group: uuid.UUID, **columns: Any) -> str:  # noqa: ANN401 - SQL values
    """A new incident in `group` with these SLA result (and status) columns set."""
    a = world.a
    made = await world.create(a, a.admin)
    values = {"group_id": group, **columns}
    sets = ", ".join(f"{name} = ${i + 2}" for i, name in enumerate(values))
    await world.sql(
        f"UPDATE work_items SET {sets} WHERE id = $1",  # noqa: S608 - the test's own column names
        uuid.UUID(made["id"]),
        *values.values(),
    )
    if columns.get("status_category") == "resolved":
        await world.sql(
            "UPDATE work_items SET resolved_at = now() WHERE id = $1", uuid.UUID(made["id"])
        )
    return str(made["id"])


def _measures(result: dict[str, Any], group: uuid.UUID) -> dict[str, Any]:
    codes = [m["code"] for m in result["measures"]]
    return dict(zip(codes, by_key(result)[str(group)], strict=True))


async def test_ac1_resolution_compliance_by_group_matches_the_records(world: World) -> None:
    a = world.a
    group = await _group(world)
    for state, breached in (("met", False), ("met", False), ("breached", True)):
        await _incident(
            world, group, resolution_sla_state=state, resolution_breached=breached, **RESOLVED
        )
    # No decided target (no SLA applied): counted, never part of the compliance rate.
    await _incident(world, group, **RESOLVED)
    result = await ran(world, a, a.admin, **_definition("incidents_resolution_sla_by_group"))
    values = _measures(result, group)
    assert values["count"] == 4
    assert values["resolution_breached_count"] == 1
    assert round(float(values["resolution_compliance"]), 2) == round(200 / 3, 2)  # percent


async def test_ac2_approaching_breach_is_exactly_the_open_records_past_warning(
    world: World,
) -> None:
    a = world.a
    group = await _group(world)
    warned = await _incident(world, group, resolution_sla_state="warning")
    first = await _incident(world, group, first_response_sla_state="warning")
    await _incident(world, group, resolution_sla_state="running")  # not past warning
    await _incident(world, group, resolution_sla_state="warning", **RESOLVED)  # not open
    result = await ran(world, a, a.admin, **_definition("incidents_sla_approaching_breach"))
    in_group = {
        "and": [result["drill_all"], {"field": "group_id", "op": "eq", "value": str(group)}]
    }
    listed = await world.call(
        "GET", BASE, a, a.admin, params={"filter": json.dumps(in_group), "limit": "100"}
    )
    assert listed.status_code == 200, listed.text
    assert {row["id"] for row in listed.json()["items"]} == {warned, first}


async def test_ac3_a_breached_then_reopened_incident_counts_once(world: World) -> None:
    a = world.a
    group = await _group(world)
    await _incident(
        world,
        group,
        resolution_sla_state="breached",
        resolution_breached=True,
        reopen_count=1,
        **RESOLVED,
    )
    result = await ran(world, a, a.admin, **_definition("incidents_resolution_sla_by_group"))
    values = _measures(result, group)
    assert (values["count"], values["resolution_breached_count"]) == (1, 1)
