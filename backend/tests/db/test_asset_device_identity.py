"""An asset's hostname, MAC and IP (BID-007): kept one way, refused with a code, found, matched.

- Any common MAC form, an IPv6 written long and a hostname in capitals are kept normalised; a
  wrong value is refused with its own code (labelled, never the cell); "" clears.
- The list filters by MAC address as kept; search finds a MAC (any form) or an IP (item 7 a).
- Import (D-246, the coordinator's condition): a row whose serial is one asset's while its MAC is
  another live asset's is held for a person, never an overwrite of either; a row with no serial
  names the asset holding its MAC as a candidate.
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
from tests.db.test_assets_api import BASE, _product
from tests.db.test_import_core import ListReader, _db, _process
from tests.db.test_incidents_api import Org, World, field_codes
from tests.db.test_knowledge_api import _match

world = test_incidents_api.world  # the incident world fixture, reused

HEADER = ["Name", "Product", "Serial number", "MAC address"]


async def test_the_identity_is_kept_normalised_and_cleared(world: World) -> None:
    a = world.a
    tag = uuid.uuid4().hex[:6]
    made = await _asset(
        world,
        a,
        f"Device {tag}",
        hostname="NWB-LAP-42.Corp.Example.",
        mac_address="AA-BB-CC-DD-EE-0F",
        ip_address="2001:0DB8:0000:0000:0000:0000:0000:0001",
    )
    assert (made["hostname"], made["mac_address"], made["ip_address"]) == (
        "nwb-lap-42.corp.example",
        "aa:bb:cc:dd:ee:0f",
        "2001:db8::1",
    )
    moved = await world.call(
        "PATCH",
        f"{BASE}/{made['id']}",
        a,
        a.admin,
        json={"ip_address": "10.0.4.17", "mac_address": ""},
        headers=_match(made["version"]),
    )
    assert moved.status_code == 200, moved.text
    assert (moved.json()["ip_address"], moved.json()["mac_address"]) == ("10.0.4.17", None)


async def test_a_wrong_value_is_refused_with_its_own_code(world: World) -> None:
    a = world.a
    made = await _asset(world, a, f"Refused {uuid.uuid4().hex[:6]}")
    refused = await world.call(
        "PATCH",
        f"{BASE}/{made['id']}",
        a,
        a.admin,
        json={
            "hostname": "under_score",
            "mac_address": "ff:ff:ff:ff:ff:ff",
            "ip_address": "10.0.4",
        },
        headers=_match(made["version"]),
    )
    assert refused.status_code == 422, refused.text
    assert field_codes(refused) == {
        "hostname": "invalid_hostname",
        "mac_address": "invalid_mac_address",
        "ip_address": "invalid_ip_address",
    }


async def test_the_list_filters_by_mac_address(world: World) -> None:
    a = world.a
    tag = uuid.uuid4().hex[:6]
    mac = f"02:00:00:{tag[0:2]}:{tag[2:4]}:{tag[4:6]}"
    await _asset(world, a, f"Filtered {tag}", mac_address=mac.upper())
    await _asset(world, a, f"Other {tag}")
    found = await world.call(
        "GET",
        f"{BASE}?filter=" + json.dumps({"field": "mac_address", "op": "eq", "value": mac}),
        a,
        a.admin,
    )
    assert found.status_code == 200, found.text
    assert [x["name"] for x in found.json()["items"]] == [f"Filtered {tag}"]


async def test_search_finds_an_asset_by_its_mac_in_any_form_or_its_ip(world: World) -> None:
    """Item 7 (a): search finds a device by MAC (any common form) or by IP."""
    a = world.a
    tag = uuid.uuid4().hex[:6]
    mac = f"02:00:00:{tag[0:2]}:{tag[2:4]}:{tag[4:6]}"
    ip = f"10.{int(tag[0:2], 16)}.{int(tag[2:4], 16)}.{int(tag[4:6], 16) or 1}"
    await _asset(world, a, f"Device {tag}", mac_address=mac, ip_address=ip)
    await _asset(world, a, f"Bystander {tag}")

    async def names(query: str) -> list[str]:
        found = await world.call("GET", f"{BASE}?{query}", a, a.admin)
        assert found.status_code == 200, found.text
        return [x["name"] for x in found.json()["items"]]

    dashed = mac.upper().replace(":", "-")
    assert await names(f"search={dashed}") == [f"Device {tag}"]
    assert await names(f"search={ip}") == [f"Device {tag}"]


async def _run(world: World, org: Org, rows: list[list[str]]) -> uuid.UUID:
    """An add-or-update run matched by serial, with a MAC column, as the org's admin."""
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


async def _held(world: World, org: Org, run_id: uuid.UUID) -> dict[int, dict[str, Any]]:
    got = await world.call(
        "GET", f"/imports/runs/{run_id}/rows", org, org.admin, params={"outcome": "needs_review"}
    )
    assert got.status_code == 200, got.text
    return {row["row_number"]: row for row in got.json()["items"]}


async def _versions(world: World, org: Org, *assets: dict[str, Any]) -> dict[str, Any]:
    rows = await world.sql(
        "SELECT id, name, serial_number, mac_address, version FROM assets"
        " WHERE tenant_id = $1 AND id = ANY($2::uuid[])",
        org.tenant,
        [uuid.UUID(x["id"]) for x in assets],
    )
    return {str(r["id"]): r for r in rows}


async def test_a_serial_and_a_mac_naming_two_assets_go_to_review_never_an_overwrite(
    world: World,
) -> None:
    a = world.a
    p = uuid.uuid4().hex[:6]
    product = f"MAC laptop {p}"
    await _product(world, a, "laptop", product)
    alpha = await _asset(world, a, f"Alpha {p}", serial_number=f"MC-{p}-A")
    beta = await _asset(world, a, f"Beta {p}", mac_address=f"02:aa:00:00:{p[:2]}:{p[2:4]}")
    run_id = await _run(
        world,
        a,
        # Alpha's serial with Beta's MAC: which device it is, is a person's call.
        [[f"Alpha {p}", product, f"MC-{p}-A", f"02-AA-00-00-{p[:2]}-{p[2:4]}"]],
    )
    held = await _held(world, a, run_id)
    assert set(held) == {2}  # file rows: the header is 1
    assert held[2]["problems"] == [
        {"field": "mac_address", "code": "import_review_serial_mac_conflict", "params": {}}
    ]
    assert held[2]["review"]["candidates"] == [
        {"role": "serial", "id": alpha["id"], "tag": alpha["tag"]},
        {"role": "mac", "id": beta["id"], "tag": beta["tag"]},
    ]
    now = await _versions(world, a, alpha, beta)  # neither asset was touched
    assert (now[alpha["id"]]["mac_address"], now[alpha["id"]]["version"]) == (
        None,
        alpha["version"],
    )
    assert (now[beta["id"]]["serial_number"], now[beta["id"]]["version"]) == (
        None,
        beta["version"],
    )


async def test_no_serial_and_one_asset_holding_the_mac_updates_that_asset(world: World) -> None:
    """S3, the plan's order (serial, then MAC): a unique MAC finds the asset; never a new one."""
    a = world.a
    p = uuid.uuid4().hex[:6]
    product = f"MAC update {p}"
    await _product(world, a, "laptop", product)
    held_mac = f"02:bb:00:00:{p[:2]}:{p[2:4]}"
    # A tag: a MAC match updates its asset by tag, as a reviewer's "link" does (an untagged
    # holder stays a person's call).
    gamma = await _asset(world, a, f"Gamma {p}", mac_address=held_mac, tag=f"MACT-{p}")
    run_id = await _run(world, a, [[f"Gamma renamed {p}", product, "", held_mac.upper()]])
    assert await _held(world, a, run_id) == {}
    run = (await world.sql("SELECT * FROM import_runs WHERE id = $1", run_id))[0]
    assert (run["created_count"], run["updated_count"]) == (0, 1), dict(run)
    now = (await _versions(world, a, gamma))[gamma["id"]]
    assert now["name"] == f"Gamma renamed {p}"
    assert now["version"] == gamma["version"] + 1
    assert now["serial_number"] is None  # no serial reported: none is set


async def test_no_serial_and_a_mac_two_assets_hold_goes_to_review(world: World) -> None:
    a = world.a
    p = uuid.uuid4().hex[:6]
    product = f"MAC twice {p}"
    await _product(world, a, "laptop", product)
    shared = f"02:cc:00:00:{p[:2]}:{p[2:4]}"
    one = await _asset(world, a, f"One {p}", mac_address=shared)
    two = await _asset(world, a, f"Two {p}", mac_address=shared)  # a reused MAC: allowed
    run_id = await _run(world, a, [[f"Which {p}", product, "", shared]])
    held = await _held(world, a, run_id)
    assert [pr["code"] for pr in held[2]["problems"]] == ["import_review_no_serial"]
    roles = {(c["role"], c["id"]) for c in held[2]["review"]["candidates"]}
    assert roles == {("mac", one["id"]), ("mac", two["id"])}
    now = await _versions(world, a, one, two)
    assert (now[one["id"]]["version"], now[two["id"]]["version"]) == (
        one["version"],
        two["version"],
    )


async def test_an_untagged_mac_holder_stays_a_persons_call(world: World) -> None:
    """S3: the match updates by tag; a holder without one goes to review, never updated."""
    a = world.a
    p = uuid.uuid4().hex[:6]
    product = f"MAC untagged {p}"
    await _product(world, a, "laptop", product)
    mac = f"02:dd:00:00:{p[:2]}:{p[2:4]}"
    holder = await _asset(world, a, f"Untagged {p}", mac_address=mac)
    await world.sql(
        "UPDATE assets SET tag = NULL WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(holder["id"]),
    )
    run_id = await _run(world, a, [[f"Untagged row {p}", product, "", mac]])
    held = await _held(world, a, run_id)
    assert [pr["code"] for pr in held[2]["problems"]] == ["import_review_no_serial"]
    assert [c["role"] for c in held[2]["review"]["candidates"]] == ["mac"]
    now = (await _versions(world, a, holder))[holder["id"]]
    assert now["version"] == holder["version"]
