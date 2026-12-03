"""Lane A's queued jobs while a licence is read-only (ADR-055, D-201: Refuse).

A read-only tenant's queued job is refused with the labelled `read_only_mode`, and can be asked
for again after a restore; another tenant's job in the same run goes ahead. Bulk jobs have no
failure column: each item not yet done is skipped with the refusal, and the job fails. Imports
fail with the code, as knowledge imports do (lane B's worked example).
"""

import uuid

import pytest

from app.modules.assets.service.bulk_jobs import run_asset_bulk_jobs
from app.modules.assets.service.imports import run_asset_imports
from app.shared import tenants
from tests.db import test_incidents_api
from tests.db.test_asset_bulk_merge_import_api import BASE, _asset, _bulk, _import, _job, _run
from tests.db.test_incidents_api import World

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused


@pytest.fixture
def a_read_only(world: World, monkeypatch: pytest.MonkeyPatch) -> World:
    """Org A's licence is read-only for background work; org B's is active."""
    a = world.a

    async def state(tenant: uuid.UUID, _session: object) -> tenants.WriteState:
        if tenant == a.tenant:
            return tenants.WriteState(writable=False, state="read_only", reason="suspended")
        return tenants.WriteState(writable=True, state="active")

    monkeypatch.setattr(tenants, "_write_state", [state])
    monkeypatch.setattr(tenants, "_last_seen", {})
    return world


async def test_a_read_only_tenant_s_bulk_job_is_refused_item_by_item(a_read_only: World) -> None:
    world = a_read_only
    a, b = world.a, world.b
    first = await _asset(world, a, "Paused 1")
    second = await _asset(world, a, "Paused 2")
    theirs = await _asset(world, b, "Runs")
    asked = await _bulk(
        world, a, a.admin,
        {"action": "edit", "asset_ids": [first["id"], second["id"]], "changes": {"location": "X"}},
    )  # fmt: skip
    runs = await _bulk(
        world, b, b.admin,
        {"action": "edit", "asset_ids": [theirs["id"]], "changes": {"location": "Y"}},
    )  # fmt: skip
    assert asked.status_code == 202, asked.text
    assert runs.status_code == 202, runs.text
    await _run(world, run_asset_bulk_jobs)
    refused = (await world.call("GET", f"{BASE}/bulk-jobs/{asked.json()['id']}", a, a.admin)).json()
    assert (refused["status"], refused["skipped_count"], refused["done_count"]) == ("failed", 2, 0)
    assert refused["processed"] == refused["total"] == 2
    assert {(r["id"], r["outcome"], r["code"]) for r in refused["results"]} == {
        (first["id"], "skipped", "read_only_mode"),
        (second["id"], "skipped", "read_only_mode"),
    }
    assert refused["results"][0]["params"] == {"category": "queued_jobs", "reason": "suspended"}
    # Nothing changed in the read-only tenant; the other tenant's job ran.
    rows = await world.sql(
        "SELECT location FROM assets WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(first["id"]),
    )
    assert rows[0]["location"] is None
    done = (await world.call("GET", f"{BASE}/bulk-jobs/{runs.json()['id']}", b, b.admin)).json()
    assert (done["status"], done["done_count"]) == ("done", 1)


async def test_a_read_only_tenant_s_import_fails_with_the_labelled_code(a_read_only: World) -> None:
    world = a_read_only
    a, b = world.a, world.b
    csv = b"Name,Serial number\nPaused,RO-1\n"
    refused = await _import(world, a, csv)
    runs = await _import(world, b, b"Name,Serial number\nRuns,RO-2\n")
    assert refused.status_code == 201, refused.text
    assert runs.status_code == 201, runs.text
    await _run(world, run_asset_imports)
    job = await _job(world, a, refused.json())
    assert (job["status"], job["failure"]) == ("failed", "read_only_mode")
    assert (await _job(world, b, runs.json()))["status"] != "queued"  # B's ran
