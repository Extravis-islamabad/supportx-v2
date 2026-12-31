"""A data-wipe record before disposing of a device that stores data (B9 data-wipe, D-257). Real PG.

The incident world: org A's admin holds every right. The seeded type tree has `computer` →
`laptop`; `furniture` is unrelated. A type stores data when it (or the nearest type above it that
says) has `holds_data` (lane A's 9058). Pinned here: each method's rules (a vendor's service names
the vendor and its certificate; other needs a note; the rest a person); every way into a disposed
state is refused without a live record when the type (or an ancestor) stores data, and allowed
when it doesn't; disposing consumes the record and the history names the rule that applied; an
approved disposal request whose type started storing data since needs the record at completion
(the approval stands); a restricted vendor is masked; the certificate is the person's own clean
file of the tenant; If-Match; the outbox, the audit and the asset's history in the same save; RLS.
"""

import json
import uuid
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.tenancy import TenantContext
from app.modules.assets.service.bulk_jobs import run_asset_bulk_jobs
from tests.db import test_incidents_api
from tests.db.test_asset_bulk_merge_import_api import _bulk, _run
from tests.db.test_asset_disposal_approval import (
    RECORD,
    _approved,
    _card,
    _dispose,
    _fresh,
    _retired,
    _setting,
    _stage,
    _step,
)
from tests.db.test_asset_moves_api import _move, _states
from tests.db.test_assets_api import _types
from tests.db.test_contracts_api import _grant, _vendor
from tests.db.test_incidents_api import Org, World, field_codes, problem
from tests.db.test_knowledge_api import _match, _new
from tests.db.test_users_api import seed_users

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

BASE = "/assets"
TODAY = "2026-12-01"  # in the past for any run of these tests
WIPED = {"method": "overwrite", "wiped_on": TODAY}


# --- helpers ----------------------------------------------------------------------------------


def _path(asset: dict[str, Any]) -> str:
    return f"{BASE}/{asset['id']}/disposal-wipe"


async def _stores_data(
    world: World, org: Org, api_name: str = "computer", *, value: bool | None = True
) -> None:
    """Lane A's setting on a type, through its own API (If-Match)."""
    found = (await _types(world, org))[api_name]
    changed = await world.call(
        "PATCH", f"{BASE}/product-types/{found['id']}", org, org.admin,
        json={"holds_data": value}, headers=_match(found["version"]),
    )  # fmt: skip
    assert changed.status_code == 200, changed.text


async def _record(
    world: World,
    asset: dict[str, Any],
    user: uuid.UUID | None = None,
    **body: Any,  # noqa: ANN401 - JSON
) -> Any:  # noqa: ANN401 - httpx response
    a = world.a
    values = {**WIPED, "wiped_by_id": str(a.admin), **body}
    return await world.call("POST", _path(asset), a, user or a.admin, json=values, headers=_new())


async def _wipe_card(
    world: World, asset: dict[str, Any], user: uuid.UUID | None = None
) -> dict[str, Any]:
    a = world.a
    got = await world.call("GET", _path(asset), a, user or a.admin)
    assert got.status_code == 200, got.text
    return dict(got.json())


async def _file(
    world: World, org: Org, owner: uuid.UUID, *, state: str = "clean", name: str = "cert.pdf"
) -> uuid.UUID:
    """A stored file as the person's own editor draft (no bytes: the record only links it)."""
    file_id = uuid.uuid4()
    await world.sql(
        "INSERT INTO files (id, tenant_id, name, size, sha256, content_type, kind, state,"
        " data_key_id, object_key, stored_size, source, created_by)"
        " VALUES ($1, $2, $3, 12, $4, 'application/pdf', 'other', $5, $6, $7, 12, 'ui', $8)",
        file_id, org.tenant, name, bytes(32), state, uuid.uuid4(), f"{org.tenant}/{file_id}",
        owner,
    )  # fmt: skip
    await world.sql(
        "INSERT INTO file_links (id, tenant_id, file_id, owner_type, owner_id)"
        " VALUES ($1, $2, $3, 'draft', $4)",
        uuid.uuid4(), org.tenant, file_id, owner,
    )  # fmt: skip
    return file_id


def _lines(history: dict[str, Any], field: str) -> list[tuple[Any, Any]]:
    return [
        (c["old"], c["new"])
        for item in history["items"]
        for c in item["changes"]
        if c["field"] == field
    ]


async def _history(world: World, asset: dict[str, Any]) -> dict[str, Any]:
    a = world.a
    got = await world.call("GET", f"{BASE}/{asset['id']}/history", a, a.admin)
    assert got.status_code == 200, got.text
    return dict(got.json())


# --- the record's rules ------------------------------------------------------------------------


async def test_each_method_asks_for_what_it_needs(world: World) -> None:
    a = world.a
    await _stores_data(world, a)
    asset = await _retired(world, "Rules")
    # Clear, purge and destroy name the person who wiped it.
    no_person = await _record(world, asset, wiped_by_id=None, method="degauss")
    assert field_codes(no_person) == {"wiped_by_id": "asset_wipe_person_required"}
    # A vendor's service names the vendor and (D-257, the lanes' recommendation) its certificate.
    by_vendor = await _record(world, asset, wiped_by_id=None, method="vendor_service")
    assert field_codes(by_vendor) == {
        "vendor_id": "asset_wipe_vendor_required",
        "certificate_file_id": "asset_wipe_certificate_required",
    }
    # Other says what was done.
    other = await _record(world, asset, method="other", note="  ")
    assert field_codes(other) == {"note": "asset_wipe_note_required"}
    # Never after today (the tenant's calendar).
    future = await _record(world, asset, wiped_on="2999-01-01")
    assert field_codes(future) == {"wiped_on": "asset_wipe_date_in_future"}
    # A person who is not active in the tenant is refused.
    stranger = await _record(world, asset, wiped_by_id=str(uuid.uuid4()))
    assert field_codes(stranger) == {"wiped_by_id": "approver_not_active"}
    # A vendor's service with its vendor and certificate, no person: recorded.
    vendor = await _vendor(world, a, "Shred Co")
    certificate = await _file(world, a, a.admin)
    made = await _record(
        world, asset, wiped_by_id=None, method="vendor_service", vendor_id=vendor,
        certificate_file_id=str(certificate),
    )  # fmt: skip
    assert made.status_code == 201, made.text
    record = made.json()["record"]
    assert (record["method"], record["vendor_id"], record["wiped_by_id"]) == (
        "vendor_service",
        vendor,
        None,
    )
    assert made.headers["ETag"] == f'"{record["version"]}"'
    # One live record per asset: a second is refused (change that one).
    assert problem(await _record(world, asset)) == (409, "asset_disposal_wipe_exists")


async def test_a_vendor_on_another_method_is_dropped(world: World) -> None:
    a = world.a
    asset = await _retired(world, "Dropped vendor")
    vendor = await _vendor(world, a, "Not used")
    made = await _record(world, asset, vendor_id=vendor)
    assert made.status_code == 201, made.text
    assert made.json()["record"]["vendor_id"] is None


# --- the check: every way into a disposed state -------------------------------------------------


async def test_a_device_that_stores_data_is_refused_without_a_record_on_every_path(
    world: World,
) -> None:
    a = world.a
    states = await _states(world, a)
    # The parent type stores data: its child (laptop) inherits it.
    await _stores_data(world, a, "computer")
    asset = await _retired(world, "Stores data")
    assert problem(await _dispose(world, asset, RECORD)) == (409, "asset_disposal_wipe_required")
    moved = await _move(world, a, asset, states["disposed"], "Gone")
    assert problem(moved) == (409, "asset_disposal_wipe_required")
    # A bulk move, right away.
    bulk = await world.call(
        "POST", f"{BASE}/bulk-moves", a, a.admin,
        json={"items": [{"asset_id": asset["id"], "version": asset["version"]}],
              "to_state_id": states["disposed"], "reason": "Gone"},
    )  # fmt: skip
    assert bulk.status_code == 200, bulk.text
    assert [(r["moved"], r["code"]) for r in bulk.json()] == [
        (False, "asset_disposal_wipe_required")
    ]
    # A bulk job's move.
    job = await _bulk(
        world, a, a.admin,
        {"action": "move", "asset_ids": [asset["id"]],
         "changes": {"to_state_id": states["disposed"], "reason": "Gone"}},
    )  # fmt: skip
    assert job.status_code == 202, job.text
    await _run(world, run_asset_bulk_jobs)
    done = (await world.call("GET", f"{BASE}/bulk-jobs/{job.json()['id']}", a, a.admin)).json()
    assert [(r["outcome"], r["code"]) for r in done["results"]] == [
        ("skipped", "asset_disposal_wipe_required")
    ]
    assert (await _fresh(world, asset))["state_id"] == states["retired"]
    # The card says so before the first click.
    card = await _wipe_card(world, asset)
    assert (card["required"], card["record"]) == (True, None)
    assert (await _card(world, asset))["wipe_required"] is True


async def test_a_component_without_a_record_is_named_when_disposed_with_its_parent(
    world: World,
) -> None:
    """components="dispose": the parent has its record, a fitted one that stores data has none.

    Refused as a whole (nothing half done), naming the component by its tag (lane A's review):
    a bare `asset_disposal_wipe_required` would read as the parent's own, which is recorded.
    """
    a = world.a
    states = await _states(world, a)
    await _stores_data(world, a, "computer")
    server = await _retired(world, "Server")
    disk = await _retired(world, "Disk", tag=f"DSK-{uuid.uuid4().hex[:6]}")
    fitted = await world.call(
        "PUT", f"{BASE}/{disk['id']}/holder", a, a.admin,
        json={"kind": "asset", "id": server["id"]}, headers=_match(disk["version"]),
    )  # fmt: skip
    assert fitted.status_code == 200, fitted.text
    assert (await _record(world, server)).status_code == 201
    server = await _fresh(world, server)
    refused = await _dispose(world, server, {**RECORD, "components": "dispose"})
    assert problem(refused) == (409, "asset_disposal_component_wipe_required")
    assert refused.json()["params"] == {"asset": disk["tag"]}
    # One transaction: neither moved, and the parent's record is still there to use.
    assert (await _fresh(world, server))["state_id"] == states["retired"]
    assert (await _fresh(world, disk))["state_id"] == states["retired"]
    assert (await _wipe_card(world, server))["record"]["consumed_at"] is None
    # Detached instead, the parent alone is disposed with its own record.
    server = await _fresh(world, server)
    detached = await _dispose(world, server, {**RECORD, "components": "detach"})
    assert detached.status_code == 200, detached.text
    assert (await _fresh(world, disk))["state_id"] == states["retired"]


async def test_a_type_that_stores_no_data_disposes_as_before_with_no_extra_line(
    world: World,
) -> None:
    a = world.a
    await _stores_data(world, a, "computer")
    desk = await _retired(world, "Desk", api_name="furniture")
    assert (await _wipe_card(world, desk))["required"] is False
    assert (await _dispose(world, desk, RECORD)).status_code == 200
    # No record applied: no data_wipe_check line (tenants that never use wipes see no noise).
    assert _lines(await _history(world, desk), "data_wipe_check") == []
    # A child type that says otherwise wins over its parent (lane A's resolution, read now).
    await _stores_data(world, a, "laptop", value=False)
    laptop = await _retired(world, "Exempt laptop")
    assert (await _dispose(world, laptop, RECORD)).status_code == 200


async def test_disposing_after_the_record_uses_it_up(world: World) -> None:
    a = world.a
    await _stores_data(world, a, "computer")
    asset = await _retired(world, "Recorded first")
    made = await _record(world, asset, method="physical_destruction")
    assert made.status_code == 201, made.text
    wipe_id = uuid.UUID(made.json()["record"]["id"])
    asset = await _fresh(world, asset)  # the record leaves the asset's version alone
    disposed = await _dispose(world, asset, RECORD)
    assert disposed.status_code == 200, disposed.text
    (row,) = await world.sql(
        "SELECT consumed_at, version FROM asset_disposal_wipes WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        wipe_id,
    )
    assert row["consumed_at"] is not None
    assert row["version"] == 2
    card = await _wipe_card(world, asset)
    assert card["record"]["id"] == str(wipe_id)
    assert card["record"]["consumed_at"] is not None
    # The history names the rule that applied, and the record's own line came first.
    history = await _history(world, asset)
    assert _lines(history, "data_wipe") == [(None, "physical_destruction")]
    assert _lines(history, "data_wipe_check") == [(None, "physical_destruction")]
    # Used up: a disposed asset takes no new record.
    assert problem(await _record(world, asset)) == (409, "asset_already_disposed")
    events = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'assets.disposal_wipe.changed' ORDER BY created_at",
        a.tenant,
    )
    changes = [json.loads(e["envelope"])["payload"]["change"] for e in events]
    assert changes == ["recorded", "consumed"]


async def test_an_approved_request_needs_the_record_if_the_type_stores_data_since(
    world: World,
) -> None:
    a = world.a
    await _setting(world, a, mode="all", stages=[_stage(a.lead)])
    asset = await _retired(world, "Approved before")
    request = await _approved(world, asset, a.lead)
    # Lane A's admin says the type stores data after the approval: the approval stands, the
    # completion checks the type as it is now.
    await _stores_data(world, a, "computer")
    refused = await _step(world, asset, request, "complete")
    assert problem(refused) == (409, "asset_disposal_wipe_required")
    assert (await _card(world, asset))["request"]["status"] == "approved"
    assert (await _record(world, asset)).status_code == 201
    done = await _step(world, asset, request, "complete")
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "completed"
    history = await _history(world, asset)
    assert _lines(history, "data_wipe_check") == [(None, "overwrite")]


# --- changing and removing -----------------------------------------------------------------------


async def test_change_and_remove_need_the_version_read(world: World) -> None:
    a = world.a
    await _stores_data(world, a, "computer")
    asset = await _retired(world, "If-Match")
    record = (await _record(world, asset)).json()["record"]
    changed = await world.call(
        "PUT", _path(asset), a, a.admin,
        json={**WIPED, "method": "cryptographic_erase", "wiped_by_id": str(a.admin)},
        headers=_match(record["version"]),
    )  # fmt: skip
    assert changed.status_code == 200, changed.text
    assert changed.json()["record"]["method"] == "cryptographic_erase"
    stale = await world.call(
        "PUT", _path(asset), a, a.admin,
        json={**WIPED, "wiped_by_id": str(a.admin)}, headers=_match(record["version"]),
    )  # fmt: skip
    assert problem(stale) == (409, "version_conflict")
    fresh = changed.json()["record"]["version"]
    assert problem(
        await world.call("DELETE", _path(asset), a, a.admin, headers=_match(record["version"]))
    ) == (409, "version_conflict")
    removed = await world.call("DELETE", _path(asset), a, a.admin, headers=_match(fresh))
    assert removed.status_code == 204, removed.text
    # Removed: the device waits for a record again.
    assert problem(await _dispose(world, await _fresh(world, asset), RECORD)) == (
        409,
        "asset_disposal_wipe_required",
    )
    history = await _history(world, asset)
    assert set(_lines(history, "data_wipe")) == {
        (None, "overwrite"),
        ("overwrite", "cryptographic_erase"),
        ("cryptographic_erase", None),
    }
    for action in ("recorded", "changed", "removed"):
        audited = await world.sql(
            "SELECT count(*) AS n FROM audit_entries WHERE tenant_id = $1"
            " AND action = $2 AND outcome = 'done'",
            a.tenant,
            f"asset_disposal_wipe.{action}",
        )
        assert audited[0]["n"] == 1, action


async def test_a_technician_never_records_a_wipe(world: World) -> None:
    a = world.a
    asset = await _retired(world, "Technician")
    refused = await _record(world, asset, user=a.tech_a)
    assert problem(refused)[0] == 403


# --- the vendor and the certificate ---------------------------------------------------------------


async def test_a_restricted_vendor_is_masked(world: World) -> None:
    a = world.a
    asset = await _retired(world, "Masked vendor")
    vendor = await _vendor(world, a, "Secret Shredders")
    certificate = await _file(world, a, a.admin)
    made = await _record(
        world, asset, wiped_by_id=None, method="vendor_service", vendor_id=vendor,
        certificate_file_id=str(certificate),
    )  # fmt: skip
    assert made.status_code == 201, made.text
    seen = (await _wipe_card(world, asset))["record"]
    assert (seen["vendor_name"], seen["vendor_restricted"]) == ("Secret Shredders", False)
    (reader,) = await seed_users(
        world.db, a.tenant, [{"user_type": "technician", "display_name": "Wipe reader",
                              "email": f"wipe.reader.{uuid.uuid4().hex[:8]}@example.test"}],
    )  # fmt: skip
    await _grant(world, reader, ["assets.view"])
    narrow = (await _wipe_card(world, asset, reader))["record"]
    assert (narrow["vendor_id"], narrow["vendor_name"], narrow["vendor_restricted"]) == (
        None,
        None,
        True,
    )
    # A vendor named by a record can't be deleted (procurement asks the modules).
    found = await world.call("GET", f"/procurement/vendors/{vendor}", a, a.admin)
    assert found.status_code == 200, found.text
    deleted = await world.call(
        "DELETE", f"/procurement/vendors/{vendor}", a, a.admin,
        headers=_match(found.json()["version"]),
    )  # fmt: skip
    assert problem(deleted) == (409, "vendor_in_use")


async def test_the_certificate_is_the_person_s_own_clean_file_of_the_tenant(world: World) -> None:
    a, b = world.a, world.b
    asset = await _retired(world, "Certificate")
    scanning = await _file(world, a, a.admin, state="scanning")
    refused = await _record(world, asset, certificate_file_id=str(scanning))
    assert field_codes(refused) == {"certificate_file_id": "asset_wipe_certificate_not_clean"}
    infected = await _file(world, a, a.admin, state="infected")
    assert field_codes(await _record(world, asset, certificate_file_id=str(infected))) == {
        "certificate_file_id": "unknown_value"
    }
    someone_else = await _file(world, a, a.tech_a)
    assert field_codes(await _record(world, asset, certificate_file_id=str(someone_else))) == {
        "certificate_file_id": "unknown_value"
    }
    other_tenant = await _file(world, b, b.admin)
    assert field_codes(await _record(world, asset, certificate_file_id=str(other_tenant))) == {
        "certificate_file_id": "unknown_value"
    }
    clean = await _file(world, a, a.admin, name="wipe-certificate.pdf")
    made = await _record(world, asset, certificate_file_id=str(clean))
    assert made.status_code == 201, made.text
    record = made.json()["record"]
    assert record["certificate"] == {
        "id": str(clean),
        "name": "wipe-certificate.pdf",
        "state": "clean",
    }
    (link,) = await world.sql(
        "SELECT owner_type, owner_id, record_type, record_id FROM file_links"
        " WHERE tenant_id = $1 AND file_id = $2",
        a.tenant,
        clean,
    )
    assert (link["owner_type"], str(link["owner_id"])) == ("asset_disposal_wipe", record["id"])
    assert (link["record_type"], str(link["record_id"])) == ("asset", asset["id"])
    # Kept on a change that sends it again (already the record's own).
    again = await world.call(
        "PUT", _path(asset), a, a.admin,
        json={**WIPED, "wiped_by_id": str(a.admin), "note": "Checked twice",
              "certificate_file_id": str(clean)},
        headers=_match(record["version"]),
    )  # fmt: skip
    assert again.status_code == 200, again.text


# --- RLS -----------------------------------------------------------------------------------------


async def test_wipe_records_are_isolated_by_rls(world: World) -> None:
    a, b = world.a, world.b
    asset = await _retired(world, "Only A")
    made = await _record(world, asset)
    assert made.status_code == 201, made.text
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        assert await session.scalar(text("SELECT count(*) FROM asset_disposal_wipes")) == 0
        assert (
            await session.execute(text("UPDATE asset_disposal_wipes SET note = 'x'"))
        ).rowcount == 0
    # B can't write a row into A's tenant either (RLS WITH CHECK).
    with pytest.raises(DBAPIError):
        async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
            await session.execute(
                text(
                    "INSERT INTO asset_disposal_wipes (id, tenant_id, asset_id, method, wiped_on,"
                    " wiped_by_id) VALUES (:id, :tenant, :asset, 'overwrite', '2026-12-01', :by)"
                ),
                {
                    "id": uuid.uuid4(),
                    "tenant": a.tenant,
                    "asset": uuid.UUID(asset["id"]),
                    "by": a.admin,
                },
            )
    # B's admin can't read or write A's record through the API.
    assert problem(await world.call("GET", _path(asset), b, b.admin)) == (404, "asset_not_found")
    refused = await world.call(
        "PUT", _path(asset), b, b.admin, json={**WIPED, "wiped_by_id": str(b.admin)},
        headers=_match(made.json()["record"]["version"]),
    )  # fmt: skip
    assert problem(refused) == (404, "asset_not_found")
