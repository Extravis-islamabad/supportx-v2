"""Every privileged change to a workflow is audited (architecture.md §8; REQ-RUL-026 AC3).

Adding a workflow, saving its draft, publishing it, switching it on or off and choosing the
templates that start it each write one audit entry naming the actor, the workflow and its
versions, never its content (the coordinator, 2026-12-09). A replayed create (the same
Idempotency-Key) writes none.
"""

import json
import uuid

from tests.db.test_incidents_api import CONSOLE, World, world
from tests.db.test_workflow_events import WAIT_FOR_P1

__all__ = ["world"]  # the fixture, re-used

BASE = "/automation/workflows"


async def _actions(world: World, flow: str) -> list[tuple[str, str]]:
    rows = await world.sql(
        "SELECT action, actor_id::text AS actor, details FROM audit_entries WHERE tenant_id = $1"
        " AND object_type = 'workflow' AND object_id = $2 ORDER BY occurred_at, id",
        world.a.tenant,
        flow,
    )
    for r in rows:  # the workflow's versions only, never its definition or scripts
        details = json.loads(r["details"]) if isinstance(r["details"], str) else r["details"]
        assert set(details) <= {"version", "published_version", "enabled"}, details
    return [(r["action"], r["actor"]) for r in rows]


async def test_every_workflow_change_is_audited_once(world: World) -> None:
    a = world.a
    key = {"Idempotency-Key": str(uuid.uuid4()), **CONSOLE}
    body = {"record_type": "incident", "name": f"Audited {uuid.uuid4().hex[:8]}"}
    made = await world.call("POST", BASE, a, a.admin, json=body, headers=key)
    assert made.status_code == 201, made.text
    again = await world.call("POST", BASE, a, a.admin, json=body, headers=key)
    assert again.json()["id"] == made.json()["id"]  # a replay
    flow = made.json()["id"]

    def match(version: int) -> dict[str, str]:
        return {"If-Match": f'"{version}"', **CONSOLE}

    saved = await world.call(
        "PUT",
        f"{BASE}/{flow}/draft",
        a,
        a.admin,
        json={"definition": WAIT_FOR_P1},
        headers=match(made.json()["version"]),
    )
    assert saved.status_code == 200, saved.text
    published = await world.call(
        "POST", f"{BASE}/{flow}/publish", a, a.admin, headers=match(saved.json()["version"])
    )
    assert published.status_code == 200, published.text
    templates = await world.call(
        "PUT",
        f"{BASE}/{flow}/start-templates",
        a,
        a.admin,
        json={"template_ids": []},
        headers=match(published.json()["version"]),
    )
    assert templates.status_code == 200, templates.text
    switched = await world.call(
        "PUT",
        f"{BASE}/{flow}/enabled",
        a,
        a.admin,
        json={"enabled": True},
        headers=match(templates.json()["version"]),
    )
    assert switched.status_code == 200, switched.text
    assert await _actions(world, flow) == [
        ("automation.workflow_created", str(a.admin)),
        ("automation.workflow_draft_saved", str(a.admin)),
        ("automation.workflow_published", str(a.admin)),
        ("automation.workflow_start_templates_changed", str(a.admin)),
        ("automation.workflow_enabled_changed", str(a.admin)),
    ]
