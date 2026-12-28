"""Installed software from imports: the `assets.installation` target (BID-002, S1).

A row is one title on one device. The device is an asset by tag or serial; an unknown or
ambiguous one is held for a person, and a decision applies the row to the asset they pick, never
a new asset. An unknown title becomes an "unidentified" one; past the job's cap a row fails in
words. An installation already there (by hand or by an earlier run) is left as it is.
"""

import json
import uuid
from typing import Any

import pytest

from app.core.tenancy import TenantContext
from app.modules.assets.service import installation_import
from app.shared.imports.domain import ImportActorType, ImportRunStatus
from app.shared.imports.models import ImportRun
from tests.db import test_incidents_api
from tests.db.test_asset_bulk_merge_import_api import _asset
from tests.db.test_import_core import ListReader, _db, _process
from tests.db.test_incidents_api import Org, World, field_codes

world = test_incidents_api.world  # the incident world fixture, reused

HEADER = ["Device", "Software", "Version", "Manufacturer"]
MAPPING = ["device", "title", "version", "manufacturer"]


async def _run(
    world: World, org: Org, rows: list[list[str]], user: uuid.UUID | None = None
) -> uuid.UUID:
    database = await _db(world)
    actor = user or org.admin
    try:
        async with database.tenant_session(TenantContext(org.tenant, actor)) as session:
            run = ImportRun(
                tenant_id=org.tenant,
                target=installation_import.CODE,
                actor_type=ImportActorType.USER.value,
                actor_id=actor,
                mode="add",
                match_key=None,
                mapping=MAPPING,
                dry_run=False,
                status=ImportRunStatus.QUEUED.value,
            )
            session.add(run)
            await session.flush()
            run_id = run.id
    finally:
        await database.dispose()
    await _process(world, org, run_id, ListReader(HEADER, rows))
    return run_id


async def _rows(world: World, run_id: uuid.UUID) -> dict[int, dict[str, Any]]:
    found = await world.sql(
        "SELECT row_number, outcome, problems, record_id FROM import_rows WHERE run_id = $1",
        run_id,
    )
    return {r["row_number"]: dict(r) for r in found}


async def _counts(world: World, run_id: uuid.UUID) -> tuple[int, int, int, int]:
    """(created, unchanged, failed, needs_review): the core keeps only failed and held rows."""
    [run] = await world.sql("SELECT * FROM import_runs WHERE id = $1", run_id)
    assert run["status"] == "done", dict(run)
    return (
        run["created_count"],
        run["unchanged_count"],
        run["failed_count"],
        run["needs_review_count"],
    )


async def _installations(world: World, org: Org, asset_id: str) -> list[dict[str, Any]]:
    found = await world.sql(
        "SELECT i.id, i.source, i.title_version, t.name, i.uninstalled_at"
        " FROM software_installations i"
        " JOIN software_titles t ON t.tenant_id = i.tenant_id AND t.id = i.title_id"
        " WHERE i.tenant_id = $1 AND i.asset_id = $2 AND i.deleted_at IS NULL ORDER BY t.name",
        org.tenant,
        uuid.UUID(asset_id),
    )
    return [dict(r) for r in found]


async def test_a_run_records_what_it_finds_and_a_second_run_changes_nothing(world: World) -> None:
    a = world.a
    p = uuid.uuid4().hex[:6]
    laptop = await _asset(world, a, f"Laptop {p}", serial_number=f"IN-{p}")
    rows = [
        [laptop["tag"], f"Editor {p}", "2.1", f"Maker {p}"],
        [f"in-{p}", f"Viewer {p}", "", ""],  # by serial, ignoring case; no version or maker
    ]
    assert await _counts(world, await _run(world, a, rows)) == (2, 0, 0, 0)
    found = await _installations(world, a, laptop["id"])
    assert [(i["name"], i["title_version"], i["source"]) for i in found] == [
        (f"Editor {p}", "2.1", "import"),
        (f"Viewer {p}", None, "import"),
    ]
    # Unknown titles came in as "unidentified", the maker made (the admin may configure).
    titles = await world.sql(
        "SELECT t.name, ty.meaning, m.name AS maker FROM software_titles t"
        " JOIN software_types ty ON ty.tenant_id = t.tenant_id AND ty.id = t.type_id"
        " LEFT JOIN software_manufacturers m"
        " ON m.tenant_id = t.tenant_id AND m.id = t.manufacturer_id"
        " WHERE t.tenant_id = $1 AND t.name = ANY($2::text[]) ORDER BY t.name",
        a.tenant,
        [f"Editor {p}", f"Viewer {p}"],
    )
    assert [(t["meaning"], t["maker"]) for t in titles] == [
        ("unidentified", f"Maker {p}"),
        ("unidentified", None),
    ]
    assert await _counts(world, await _run(world, a, rows)) == (0, 2, 0, 0)
    assert len(await _installations(world, a, laptop["id"])) == 2


async def test_a_manual_installation_is_never_touched(world: World) -> None:
    a = world.a
    p = uuid.uuid4().hex[:6]
    laptop = await _asset(world, a, f"Manual {p}", serial_number=f"MN-{p}")
    title = await world.call(
        "POST", "/software/titles", a, a.admin, json={"name": f"Hand {p}"},
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )  # fmt: skip
    assert title.status_code == 201, title.text
    by_hand = await world.call(
        "POST", "/software/installations", a, a.admin,
        json={"asset_id": laptop["id"], "title_id": title.json()["id"]},
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )  # fmt: skip
    assert by_hand.status_code == 201, by_hand.text
    run_id = await _run(world, a, [[laptop["tag"], f"Hand {p}", "", ""]])
    assert await _counts(world, run_id) == (0, 1, 0, 0)
    [kept] = await _installations(world, a, laptop["id"])
    assert kept["source"] == "manual"


async def test_an_unknown_device_is_held_and_a_decision_applies_it_to_an_asset(
    world: World,
) -> None:
    a = world.a
    p = uuid.uuid4().hex[:6]
    laptop = await _asset(world, a, f"Held {p}", serial_number=f"HD-{p}")
    run_id = await _run(world, a, [[f"NO-SUCH-{p}", f"Held app {p}", "", ""]])
    held = await world.call(
        "GET", f"/imports/runs/{run_id}/rows", a, a.admin, params={"outcome": "needs_review"}
    )
    [row] = held.json()["items"]
    assert row["problems"][0]["code"] == "import_review_device_unknown"
    assert await _installations(world, a, laptop["id"]) == []
    # "Add as new" can't make an asset from a software row: refused in words.
    refused = await world.call(
        "POST", f"/imports/runs/{run_id}/rows/{row['id']}/decision", a, a.admin,
        json={"decision": "accept"}, headers={"If-Match": f'"{row["version"]}"'},
    )  # fmt: skip
    assert field_codes(refused) == {"values.device": "import_installation_needs_device"}
    applied = await world.call(
        "POST", f"/imports/runs/{run_id}/rows/{row['id']}/decision", a, a.admin,
        json={"decision": "merge", "merge_into": laptop["id"]},
        headers={"If-Match": f'"{row["version"]}"'},
    )  # fmt: skip
    assert applied.status_code == 200, applied.text
    [made] = await _installations(world, a, laptop["id"])
    assert (made["name"], made["source"]) == (f"Held app {p}", "import")


async def test_past_the_cap_a_row_fails_in_words(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = world.a
    p = uuid.uuid4().hex[:6]
    monkeypatch.setattr(installation_import, "NEW_TITLES_MAX", 1)
    laptop = await _asset(world, a, f"Cap {p}", serial_number=f"CP-{p}")
    run_id = await _run(
        world, a,
        [[laptop["tag"], f"First {p}", "", ""], [laptop["tag"], f"Second {p}", "", ""]],
    )  # fmt: skip
    assert await _counts(world, run_id) == (1, 0, 1, 0)
    rows = await _rows(world, run_id)  # the failed row is kept, with its reason in words
    assert rows[3]["outcome"] == "failed"
    problems = rows[3]["problems"]
    found = json.loads(problems) if isinstance(problems, str) else problems
    assert found[0]["code"] == "import_title_cap_reached"


async def test_without_software_manage_nothing_is_recorded_and_tenants_stay_apart(
    world: World,
) -> None:
    a, b = world.a, world.b
    p = uuid.uuid4().hex[:6]
    laptop = await _asset(world, a, f"Rights {p}", serial_number=f"RG-{p}")
    rows = await _rows(
        world, await _run(world, a, [[laptop["tag"], f"App {p}", "", ""]], a.requester)
    )
    assert rows[2]["outcome"] == "failed"
    assert await _installations(world, a, laptop["id"]) == []
    # Another tenant's run never finds this tenant's asset.
    theirs = await _rows(world, await _run(world, b, [[laptop["tag"], f"App {p}", "", ""]]))
    assert theirs[2]["outcome"] == "needs_review"
