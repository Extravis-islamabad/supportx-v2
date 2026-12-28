"""Rows a person must decide in an asset import (D-246, WP-065 I4 for the EPM step).

Matched by serial: a row with no serial, or whose serial is one asset's while its name is
another's, is held as "needs review" with the reason in words (a labelled code, never the cell's
text) and nothing changes until a person decides. Link (merge) applies it to the asset they pick,
create (accept) makes a new one, ignore (reject) changes nothing; each is kept on the run's row
(who and when) and in the audit log. A decision the asset rules refuse leaves the row open.
"""

import json
import uuid
from typing import Any

from app.core.tenancy import TenantContext
from app.modules.assets.domain.batch import COLUMNS, ImportKind
from app.shared.imports.domain import ImportActorType, ImportRunStatus
from app.shared.imports.models import ImportRun
from tests.db import test_incidents_api
from tests.db.test_asset_bulk_merge_import_api import _asset
from tests.db.test_assets_api import _product
from tests.db.test_cmdb_relationships import _given
from tests.db.test_import_core import ListReader, _db, _process
from tests.db.test_incidents_api import Org, World

world = test_incidents_api.world  # the incident world fixture, reused

HEADER = ["Name", "Product", "Serial number"]


async def _run(world: World, org: Org, rows: list[list[str]]) -> uuid.UUID:
    """An add-or-update run matched by serial, for real, as the org's admin."""
    database = await _db(world)
    try:
        async with database.tenant_session(TenantContext(org.tenant, org.admin)) as session:
            run = ImportRun(
                tenant_id=org.tenant,
                target="assets.asset",
                actor_type=ImportActorType.USER.value,
                actor_id=org.admin,
                mode="add_update",
                match_key="serial_number",
                mapping=[COLUMNS[ImportKind.ASSETS][h.lower()] for h in HEADER],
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


def _json(value: Any) -> Any:  # noqa: ANN401 - asyncpg returns JSONB as text
    return json.loads(value) if isinstance(value, str) else value


async def _asset_row(world: World, org: Org, serial: str) -> dict[str, Any]:
    found = await world.sql(
        "SELECT id, name, tag, version FROM assets WHERE tenant_id = $1 AND serial_number = $2",
        org.tenant,
        serial,
    )
    assert len(found) == 1, found
    return dict(found[0])


async def _candidates_after_hiding(
    world: World, org: Org, run_id: uuid.UUID, asset: dict[str, Any]
) -> list[dict[str, Any]]:
    """The conflict row's candidates, read again after `asset` went to the trash."""
    trashed = await world.call(
        "DELETE",
        f"/assets/{asset['id']}",
        org,
        org.admin,
        headers={"If-Match": f'"{asset["version"]}"'},
    )
    assert trashed.status_code == 204, trashed.text
    again = await world.call(
        "GET", f"/imports/runs/{run_id}/rows", org, org.admin, params={"outcome": "needs_review"}
    )
    row = {r["row_number"]: r for r in again.json()["items"]}[4]
    return list(row["review"]["candidates"])


async def test_d246_held_rows_say_why_and_change_nothing_until_a_person_decides(
    world: World,
) -> None:
    a = world.a
    p = uuid.uuid4().hex[:6]
    await _product(world, a, "laptop", f"RV laptop {p}")
    await _asset(world, a, name=f"Alpha {p}", serial_number=f"RV-{p}-A")
    await _asset(world, a, name=f"Beta {p}", serial_number=f"RV-{p}-B")
    product = f"RV laptop {p}"
    run_id = await _run(
        world,
        a,
        [
            # One row per serial: the core refuses a second row with the same key in one file.
            [f"New {p}", product, f"RV-{p}-N"],  # created
            [f"Beta {p}", product, f"RV-{p}-B"],  # its own serial and name: updated
            [f"Beta {p}", product, f"RV-{p}-A"],  # serial is Alpha's, name is Beta's: review
            [f"Nameless {p}", product, ""],  # no serial: review
            [f"Gamma {p}", product, f"RV-{p}-G"],  # new serial, new name: created
        ],
    )
    run = (await world.sql("SELECT * FROM import_runs WHERE id = $1", run_id))[0]
    assert run["status"] == "done", dict(run)
    assert (run["created_count"], run["updated_count"]) == (2, 1)
    assert (run["needs_review_count"], run["awaiting_review_count"]) == (2, 2), dict(run)
    alpha = await _asset_row(world, a, f"RV-{p}-A")
    beta = await _asset_row(world, a, f"RV-{p}-B")
    assert alpha["name"] == f"Alpha {p}"  # nothing moved for the held row

    got = await world.call(
        "GET", f"/imports/runs/{run_id}/rows", a, a.admin, params={"outcome": "needs_review"}
    )
    assert got.status_code == 200, got.text
    held = {row["row_number"]: row for row in got.json()["items"]}
    assert set(held) == {4, 5}  # file rows: header is 1
    conflict, no_serial = held[4], held[5]
    assert conflict["state"] == "open"
    # The reason is a code only; the assets it names are candidates with their role, so the
    # read can blank one the reader may not view (lane B's #1089 read).
    assert conflict["problems"] == [
        {"field": "serial_number", "code": "import_review_serial_name_conflict", "params": {}}
    ]
    assert conflict["review"]["candidates"] == [
        {"role": "serial", "id": str(alpha["id"]), "tag": alpha["tag"]},
        {"role": "name", "id": str(beta["id"]), "tag": beta["tag"]},
    ]
    assert conflict["review"]["values"]["name"] == f"Beta {p}"
    assert [pr["code"] for pr in no_serial["problems"]] == ["import_review_no_serial"]

    # Read again once Beta is out of the reader's sight (here: in the trash): its role stays,
    # its id and tag are gone. Asked for now, not when the row was held.
    assert await _candidates_after_hiding(world, a, run_id, beta) == [
        {"role": "serial", "id": str(alpha["id"]), "tag": alpha["tag"]},
        {"role": "name", "id": None, "tag": None, "hidden": True},
    ]

    # Create a new asset from the conflict row: its serial is Alpha's, so the asset rules refuse
    # it and the row stays open (no decision that changed nothing is recorded).
    refused = await world.call(
        "POST",
        f"/imports/runs/{run_id}/rows/{conflict['id']}/decision",
        a,
        a.admin,
        json={"decision": "accept"},
        headers={"If-Match": f'"{conflict["version"]}"'},
    )
    assert refused.status_code == 422, refused.text
    still = await world.sql("SELECT state FROM import_rows WHERE id = $1", conflict["id"])
    assert still[0]["state"] == "open"

    # Link it to Alpha: Alpha takes the row's values, the row records who decided.
    linked = await world.call(
        "POST",
        f"/imports/runs/{run_id}/rows/{conflict['id']}/decision",
        a,
        a.admin,
        json={"decision": "merge", "merge_into": str(alpha["id"])},
        headers={"If-Match": f'"{conflict["version"]}"'},
    )
    assert linked.status_code == 200, linked.text
    assert (linked.json()["state"], linked.json()["record_id"]) == ("merged", str(alpha["id"]))
    after = await _asset_row(world, a, f"RV-{p}-A")
    assert after["name"] == f"Beta {p}"
    assert after["version"] == alpha["version"] + 1

    # Create one from the row with no serial: a new asset, numbered by the server.
    made = await world.call(
        "POST",
        f"/imports/runs/{run_id}/rows/{no_serial['id']}/decision",
        a,
        a.admin,
        json={"decision": "accept"},
        headers={"If-Match": f'"{no_serial["version"]}"'},
    )
    assert made.status_code == 200, made.text
    new_id = made.json()["record_id"]
    assert made.json()["state"] == "accepted"
    assert new_id is not None
    created = await world.sql(
        "SELECT name, serial_number, tag FROM assets WHERE id = $1", uuid.UUID(new_id)
    )
    assert created[0]["name"] == f"Nameless {p}"
    assert created[0]["serial_number"] is None
    assert created[0]["tag"]

    decided = await world.sql(
        "SELECT decision, decided_by FROM import_rows WHERE run_id = $1 AND decided_at IS NOT NULL"
        " ORDER BY row_number",
        run_id,
    )
    assert [(r["decision"], r["decided_by"]) for r in decided] == [
        ("merge", a.admin),
        ("accept", a.admin),
    ]
    audit = await world.sql(
        "SELECT details FROM audit_entries WHERE tenant_id = $1 AND action = $2 AND object_id = $3",
        a.tenant,
        "import.row_decided",
        str(run_id),
    )
    assert sorted(_json(r["details"])["decision"] for r in audit) == ["accept", "merge"]
    left = (await world.sql("SELECT * FROM import_runs WHERE id = $1", run_id))[0]
    assert left["awaiting_review_count"] == 0


async def test_d246_ignore_changes_nothing_and_another_tenant_sees_no_rows(world: World) -> None:
    a, b = world.a, world.b
    p = uuid.uuid4().hex[:6]
    await _product(world, a, "laptop", f"RV laptop {p}")
    run_id = await _run(world, a, [[f"Nameless {p}", f"RV laptop {p}", ""]])
    got = await world.call(
        "GET", f"/imports/runs/{run_id}/rows", a, a.admin, params={"outcome": "needs_review"}
    )
    row = got.json()["items"][0]
    before = await world.sql("SELECT count(*) AS n FROM assets WHERE tenant_id = $1", a.tenant)
    ignored = await world.call(
        "POST",
        f"/imports/runs/{run_id}/rows/{row['id']}/decision",
        a,
        a.admin,
        json={"decision": "reject"},
        headers={"If-Match": f'"{row["version"]}"'},
    )
    assert ignored.status_code == 200, ignored.text
    assert ignored.json()["state"] == "rejected"
    after = await world.sql("SELECT count(*) AS n FROM assets WHERE tenant_id = $1", a.tenant)
    assert after[0]["n"] == before[0]["n"]
    hidden = await world.call("GET", f"/imports/runs/{run_id}/rows", b, b.admin)
    assert hidden.status_code == 404, hidden.text


async def _priced_run(world: World, org: Org, p: str) -> uuid.UUID:
    """A real run with one held row (no serial) whose file carries a purchase price."""
    await _product(world, org, "laptop", f"RM laptop {p}")
    header = ["Name", "Product", "Serial number", "Purchase price"]
    database = await _db(world)
    try:
        async with database.tenant_session(TenantContext(org.tenant, org.admin)) as session:
            run = ImportRun(
                tenant_id=org.tenant,
                target="assets.asset",
                actor_type=ImportActorType.USER.value,
                actor_id=org.admin,
                mode="add_update",
                match_key="serial_number",
                mapping=[COLUMNS[ImportKind.ASSETS][h.lower()] for h in header],
                dry_run=False,
                status=ImportRunStatus.QUEUED.value,
            )
            session.add(run)
            await session.flush()
            run_id = run.id
    finally:
        await database.dispose()
    rows = [[f"Priced {p}", f"RM laptop {p}", "", "1200.00"]]
    await _process(world, org, run_id, ListReader(header, rows))
    return run_id


async def _held(world: World, org: Org, run_id: uuid.UUID, user: uuid.UUID) -> dict[str, Any]:
    got = await world.call(
        "GET", f"/imports/runs/{run_id}/rows", org, user, params={"outcome": "needs_review"}
    )
    assert got.status_code == 200, got.text
    [row] = got.json()["items"]
    held: dict[str, Any] = row
    return held


async def test_held_row_money_shows_only_with_view_financials(world: World) -> None:
    """A held row's values follow the record's field rules (D-157), on the server.

    The tenant admin (view_financials) reads the price as the file had it; an asset manager at
    scope `all` without view_financials, who reads every run of the target, gets no money value
    (absent, never 0) and `hidden` naming it. A discovery source's run (a system actor's) is
    masked the same way, and so is the answer to a decision on the row.
    """
    a = world.a
    p = uuid.uuid4().hex[:6]
    run_id = await _priced_run(world, a, p)
    seen = await _held(world, a, run_id, a.admin)
    assert seen["review"]["values"]["purchase_price"] == "1200.00"
    assert "hidden" not in seen["review"]
    grants = [("assets.view", "all"), ("assets.manage", "all")]
    await _given(world, a, a.requester, f"Asset keeper {p}", grants)
    masked = await _held(world, a, run_id, a.requester)
    assert "purchase_price" not in masked["review"]["values"]
    assert masked["review"]["hidden"] == ["purchase_price"]
    assert masked["review"]["values"]["name"] == f"Priced {p}"  # the rest stays

    # The same run as a discovery source's (a system actor, scheduled): still masked.
    await world.sql(
        "UPDATE import_runs SET actor_type = 'system', actor_id = $2, source_kind = 'rest',"
        " source_id = $3, trigger = 'scheduled' WHERE id = $1",
        run_id, uuid.uuid4(), uuid.uuid4(),
    )  # fmt: skip
    from_source = await _held(world, a, run_id, a.requester)
    assert "purchase_price" not in from_source["review"]["values"]
    assert from_source["review"]["hidden"] == ["purchase_price"]
    assert (await _held(world, a, run_id, a.admin))["review"]["values"]["purchase_price"]

    # The decision's answer is masked as the list is; the stored row keeps the file's values.
    decided = await world.call(
        "POST",
        f"/imports/runs/{run_id}/rows/{from_source['id']}/decision",
        a,
        a.requester,
        json={"decision": "reject"},
        headers={"If-Match": f'"{from_source["version"]}"'},
    )
    assert decided.status_code == 200, decided.text
    assert "purchase_price" not in decided.json()["review"]["values"]
    assert decided.json()["review"]["hidden"] == ["purchase_price"]
    stored = await world.sql(
        "SELECT review FROM import_rows WHERE id = $1", uuid.UUID(from_source["id"])
    )
    assert _json(stored[0]["review"])["values"]["purchase_price"] == "1200.00"
