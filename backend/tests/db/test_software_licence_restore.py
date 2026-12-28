"""A trashed software licence: listed in the trash, restored as it was (BID-046).

The coordinator (29 Dec): a trashed licence appears in the trash and restores with its seats
intact. It comes back with the same number, quantity and keys (still sealed); restoring is
refused in words while its title or licence type is in the trash; only those who manage software
see the trash or restore; another tenant sees nothing.
"""

import json
import uuid
from typing import Any

from tests.db import test_incidents_api
from tests.db.test_cmdb_relationships import _given
from tests.db.test_contracts_api import _add as _add_contract
from tests.db.test_contracts_api import _grant, _vendor
from tests.db.test_contracts_api import _type as _contract_type
from tests.db.test_drafts_api import with_key_ring
from tests.db.test_incidents_api import World, problem
from tests.db.test_software_licences_api import BASE, KEY, _licence, _match, _title, _types
from tests.db.test_users_api import seed_users

world = test_incidents_api.world  # the incident world fixture, reused


async def _trash(world: World, licence: dict[str, Any]) -> None:
    a = world.a
    gone = await world.call(
        "DELETE", f"{BASE}/licences/{licence['id']}", a, a.admin,
        headers=_match(licence["version"]),
    )  # fmt: skip
    assert gone.status_code == 204, gone.text


async def _trash_ids(world: World, user: uuid.UUID | None = None) -> Any:  # noqa: ANN401 - httpx response
    a = world.a
    return await world.call(
        "GET", f"{BASE}/licences", a, user or a.admin, params={"trash": "true", "limit": 200}
    )


async def test_a_trashed_licence_is_listed_and_restored_with_its_seats_and_keys(
    world: World,
) -> None:
    with_key_ring(world)  # the installation's field keys seal licence keys (ADR-050)
    a = world.a
    title = await _title(world, a)
    volume = (await _types(world, a))["volume"]
    made = await _licence(
        world, a, title_id=title["id"], licence_type_id=volume["id"], quantity=5, keys=[KEY]
    )
    assert made.status_code == 201, made.text
    before = made.json()
    await _trash(world, before)
    live = await world.call("GET", f"{BASE}/licences", a, a.admin, params={"limit": 200})
    assert before["id"] not in {r["id"] for r in live.json()["items"]}
    trashed = await _trash_ids(world)
    assert trashed.status_code == 200, trashed.text
    assert before["id"] in {r["id"] for r in trashed.json()["items"]}

    back = await world.call(
        "POST", f"{BASE}/licences/{before['id']}/restore", a, a.admin, headers=_match(0)
    )
    assert back.status_code == 200, back.text
    after = back.json()
    for field in ("display_id", "quantity", "key_count", "title_id", "licence_type_id"):
        assert after[field] == before[field], field
    assert KEY not in back.text  # the keys stay sealed
    assert after["version"] == before["version"] + 2  # trashed, then restored
    assert before["id"] not in {r["id"] for r in (await _trash_ids(world)).json()["items"]}
    # Audited and announced (IDs only), as every licence change is.
    audit = await world.sql(
        "SELECT count(*) AS n FROM audit_entries WHERE tenant_id = $1"
        " AND action = 'software.licence_restored' AND outcome = 'done'",
        a.tenant,
    )
    assert audit[0]["n"] == 1
    events = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'assets.software_licence.changed' AND aggregate_id = $2",
        a.tenant,
        before["id"],  # the outbox keeps the aggregate's ID as text
    )
    changes = [json.loads(e["envelope"])["payload"]["change"] for e in events]
    assert changes[-1] == "restored"
    # Once back it can't be restored again: it is no longer in the trash.
    again = await world.call(
        "POST", f"{BASE}/licences/{before['id']}/restore", a, a.admin, headers=_match(0)
    )
    assert problem(again) == (404, "software_licence_not_found")


async def test_restore_is_refused_while_its_title_or_type_is_in_the_trash(world: World) -> None:
    a = world.a
    # An own type, so it can go to the trash once no live licence uses it.
    own = await world.call(
        "POST", f"{BASE}/licence-types", a, a.admin,
        json={"name": f"Restore type {uuid.uuid4().hex[:6]}", "tracked_by": "computer",
              "allowance": "volume"},
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )  # fmt: skip
    assert own.status_code == 201, own.text
    title = await _title(world, a)
    made = await _licence(
        world, a, title_id=title["id"], licence_type_id=own.json()["id"], quantity=1
    )
    assert made.status_code == 201, made.text
    await _trash(world, made.json())
    gone = await world.call(
        "DELETE", f"{BASE}/licence-types/{own.json()['id']}", a, a.admin,
        headers=_match(own.json()["version"]),
    )  # fmt: skip
    assert gone.status_code == 204, gone.text
    refused = await world.call(
        "POST", f"{BASE}/licences/{made.json()['id']}/restore", a, a.admin, headers=_match(0)
    )
    assert problem(refused) == (409, "software_licence_restore_type_gone")

    other = await _title(world, a)
    volume = (await _types(world, a))["volume"]
    second = await _licence(
        world, a, title_id=other["id"], licence_type_id=volume["id"], quantity=1
    )
    assert second.status_code == 201, second.text
    await _trash(world, second.json())
    title_gone = await world.call(
        "DELETE", f"{BASE}/titles/{other['id']}", a, a.admin, headers=_match(other["version"])
    )
    assert title_gone.status_code == 204, title_gone.text
    refused = await world.call(
        "POST", f"{BASE}/licences/{second.json()['id']}/restore", a, a.admin, headers=_match(0)
    )
    assert problem(refused) == (409, "software_licence_restore_title_gone")


async def test_only_software_managers_see_the_trash_and_another_tenant_sees_nothing(
    world: World,
) -> None:
    a, b = world.a, world.b
    title = await _title(world, a)
    volume = (await _types(world, a))["volume"]
    made = await _licence(world, a, title_id=title["id"], licence_type_id=volume["id"], quantity=1)
    assert made.status_code == 201, made.text
    await _trash(world, made.json())
    tag = uuid.uuid4().hex[:6]
    await _given(world, a, a.requester, f"Software reader {tag}", [("software.view", "all")])
    assert (await _trash_ids(world, a.requester)).status_code == 403
    restore = await world.call(
        "POST", f"{BASE}/licences/{made.json()['id']}/restore", a, a.requester,
        headers=_match(0),
    )  # fmt: skip
    assert restore.status_code == 403, restore.text
    # Tenant B: no trashed licence of A's, and A's can't be restored from B.
    theirs = await world.call("GET", f"{BASE}/licences", b, b.admin, params={"trash": "true"})
    assert theirs.status_code == 200, theirs.text
    assert made.json()["id"] not in {r["id"] for r in theirs.json()["items"]}
    crossed = await world.call(
        "POST", f"{BASE}/licences/{made.json()['id']}/restore", b, b.admin, headers=_match(0)
    )
    assert crossed.status_code == 404, crossed.text


async def test_the_list_names_the_owner_and_restricts_the_contract(world: World) -> None:
    """BID-046: the form's owner reads by name; a reader without contracts.view gets
    "restricted" for the contract, never its number, name or ID.
    """
    a = world.a
    vendor = await _vendor(world, a)
    contract = (
        await _add_contract(world, a, vendor=vendor, type_id=await _contract_type(world, a))
    ).json()
    title = await _title(world, a)
    volume = (await _types(world, a))["volume"]
    made = await _licence(
        world, a, title_id=title["id"], licence_type_id=volume["id"], quantity=1,
        owner_id=str(a.tech_a), contract_id=contract["id"], org_wide=True,
    )  # fmt: skip
    assert made.status_code == 201, made.text

    async def row_for(user: uuid.UUID) -> dict[str, Any]:
        listed = await world.call(
            "GET", f"{BASE}/licences", a, user, params={"title_id": title["id"]}
        )
        assert listed.status_code == 200, listed.text
        [row] = listed.json()["items"]
        found: dict[str, Any] = row
        return found

    seen = await row_for(a.admin)
    assert seen["owner_name"]  # a name, never the ID
    assert seen["owner_name"] != str(a.tech_a)
    assert seen["contract_restricted"] is False
    assert contract["display_id"] in seen["contract_name"]
    (reader,) = await seed_users(
        world.db, a.tenant, [{"user_type": "technician", "display_name": "Holding reader",
                              "email": f"holding.reader.{uuid.uuid4().hex[:8]}@example.test"}],
    )  # fmt: skip
    await _grant(world, reader, ["software.view"])
    narrow = await row_for(reader)
    assert (narrow["contract_name"], narrow["contract_restricted"]) == (None, True)
