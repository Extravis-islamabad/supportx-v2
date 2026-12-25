"""The workflows a person may start on a record (VMQA-39; REQ-WF-010; lane A's design).

The record's "Start a workflow" lists what `workflow_runtime.start` would accept: the record
type's enabled, published, live workflows, with one already running marked. It is a hint: the
start itself stays the final word (403 / 409).
"""

import uuid
from datetime import UTC, datetime

from app.core.tenancy import TenantContext
from app.modules.automation.infra.models import Workflow
from tests.db.test_incidents_api import World, world
from tests.db.test_workflow_events import WAIT_FOR_P1, _start, _workflow

__all__ = ["world"]  # the fixture, re-used


async def _set(world: World, flow: uuid.UUID, **values: object) -> None:
    async with world.app.state.db.tenant_session(TenantContext(world.a.tenant)) as session:
        found = await session.get(Workflow, flow)
        assert found is not None
        for key, value in values.items():
            setattr(found, key, value)


async def _names(world: World, item: dict[str, object], user: uuid.UUID) -> dict[str, bool]:
    a = world.a
    got = await world.call(
        "GET", f"/automation/workflows/records/incident/{item['id']}/startable", a, user
    )
    assert got.status_code == 200, got.text
    return {row["name"]: row["running"] for row in got.json()}


async def test_vmqa_39_only_what_a_start_accepts_is_offered(world: World) -> None:
    a = world.a
    item = await world.create(a, a.admin)
    ready = await _workflow(world, WAIT_FOR_P1)
    running = await _workflow(world, WAIT_FOR_P1)
    disabled = await _workflow(world, WAIT_FOR_P1)
    draft = await _workflow(world, WAIT_FOR_P1)
    deleted = await _workflow(world, WAIT_FOR_P1)
    other_type = await _workflow(world, WAIT_FOR_P1)
    await _set(world, ready, name="VMQA-39 ready")
    await _set(world, running, name="VMQA-39 running")
    await _set(world, disabled, name="VMQA-39 disabled", enabled=False)
    await _set(world, draft, name="VMQA-39 draft", published_version=None)
    await _set(world, deleted, name="VMQA-39 deleted", deleted_at=datetime.now(UTC))
    await _set(world, other_type, name="VMQA-39 change", record_type="change")
    await _start(world, running, str(item["id"]))  # waits for P1: stays live

    shown = {k: v for k, v in (await _names(world, item, a.tech_a)).items() if "VMQA-39" in k}
    # A workflow for another record type never appears here (lane A's review).
    assert shown == {"VMQA-39 ready": False, "VMQA-39 running": True}


async def test_vmqa_39_needs_workflows_run_and_a_visible_record(world: World) -> None:
    a = world.a
    item = await world.create(a, a.admin)
    await _workflow(world, WAIT_FOR_P1)
    path = f"/automation/workflows/records/incident/{item['id']}/startable"
    # A requester holds no workflows.run.
    refused = await world.call("GET", path, a, a.requester)
    assert refused.status_code == 403, refused.text
    # Same tenant: a technician with workflows.run who can't see the record gets a 404 (lane B's
    # review: the cross-tenant case alone would pass on RLS).
    unseen = await world.call("GET", path, a, a.tech_b)
    assert unseen.status_code == 404, unseen.text
    # Another tenant's admin can't see the record at all.
    b = world.b
    hidden = await world.call("GET", path, b, b.admin)
    assert hidden.status_code == 404, hidden.text
