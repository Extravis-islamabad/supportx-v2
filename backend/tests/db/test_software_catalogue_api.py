"""The software catalogue (WP-065 L1; REQ-SAM-001..004; migration 0253). Real PostgreSQL with RLS.

Titles, manufacturers, categories and types through the API: a title found or added without a
type is "unidentified" (SAM-001 AC1); a type keeps a fixed meaning (SAM-002); merging
manufacturers moves their titles with history (SAM-003 AC1); a category in use is refused
(SAM-003 AC2); a suite never holds another suite (SAM-004). A title's cost follows D-164
(absent without assets.view_financials, refused on write). Tenant B never sees A's catalogue,
and the port lane B's purchase order lines use answers every ID asked.
"""

import asyncio
import uuid
from typing import Any

import asyncpg
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.tenancy import TenantContext
from app.modules.assets import software_title_refs
from app.modules.identity_access import subject_for
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import CONSOLE, Org, World, problem

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world"]  # the fixtures, re-used

BASE = "/software"
TABLES = (
    "software_titles",
    "software_manufacturers",
    "software_categories",
    "software_types",
    "software_suite_members",
)


def _match(version: int) -> dict[str, str]:
    return {"If-Match": f'"{version}"', **CONSOLE}


def _new() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4()), **CONSOLE}


async def _title(world: World, org: Org, user: uuid.UUID, **values: Any) -> Any:  # noqa: ANN401 - a response
    body = {"name": f"Title {uuid.uuid4().hex[:6]}", **values}
    return await world.call("POST", f"{BASE}/titles", org, user, json=body, headers=_new())


async def _manufacturer(world: World, org: Org, name: str) -> dict[str, Any]:
    made = await world.call(
        "POST", f"{BASE}/manufacturers", org, org.admin, json={"name": name}, headers=_new()
    )
    assert made.status_code == 201, made.text
    return dict(made.json())


async def _types(world: World, org: Org) -> dict[str, dict[str, Any]]:
    listed = await world.call("GET", f"{BASE}/types", org, org.admin)
    assert listed.status_code == 200, listed.text
    return {t["meaning"]: t for t in listed.json() if t["system"]}


async def test_a_title_without_a_type_is_unidentified_and_six_meanings_are_built_in(
    world: World,
) -> None:
    a = world.a
    types = await _types(world, a)
    assert set(types) == {
        "managed",
        "prohibited",
        "freeware",
        "shareware",
        "excluded",
        "unidentified",
    }
    made = await _title(world, a, a.admin, version_label="2024")
    assert made.status_code == 201, made.text
    assert made.json()["type_id"] == types["unidentified"]["id"]  # REQ-SAM-001 AC1
    # Listing the types again seeds nothing twice.
    assert set(await _types(world, a)) == set(types)


async def test_the_same_name_and_version_twice_is_a_conflict(world: World) -> None:
    a = world.a
    maker = await _manufacturer(world, a, f"Maker {uuid.uuid4().hex[:6]}")
    first = await _title(world, a, a.admin, name="Office", version_label="2024",
                         manufacturer_id=maker["id"])  # fmt: skip
    assert first.status_code == 201, first.text
    again = await _title(world, a, a.admin, name="office", version_label="2024",
                         manufacturer_id=maker["id"])  # fmt: skip
    assert problem(again) == (409, "software_title_exists")
    other_version = await _title(world, a, a.admin, name="Office", version_label="2021",
                                 manufacturer_id=maker["id"])  # fmt: skip
    assert other_version.status_code == 201, other_version.text  # versions group, not clash


async def test_cost_is_absent_without_the_financials_right_and_refused_on_write(
    world: World,
) -> None:
    """D-164: a technician reads titles (software.view) but never their cost."""
    a = world.a
    made = await _title(world, a, a.admin, cost="120.00")
    assert made.status_code == 201, made.text
    title = made.json()
    assert title["cost"] == "120.00"
    seen = await world.call("GET", f"{BASE}/titles/{title['id']}", a, a.tech_a)
    assert seen.status_code == 200, seen.text
    assert "cost" not in seen.json()  # absent, never null or 0
    listed = await world.call("GET", f"{BASE}/titles", a, a.tech_a)
    assert listed.status_code == 200, listed.text
    assert all("cost" not in t for t in listed.json()["items"])
    # Cost is never a filter or a sort key (it is not in the list's fields at all).
    sorted_by_cost = await world.call("GET", f"{BASE}/titles", a, a.tech_a,
                                      params={"sort": "cost"})  # fmt: skip
    assert sorted_by_cost.status_code in {400, 422}, sorted_by_cost.text


async def test_a_technician_cannot_add_titles_or_configure_the_catalogue(world: World) -> None:
    a = world.a
    assert problem(await _title(world, a, a.tech_a))[0] == 403  # software.manage
    refused = await world.call(
        "POST", f"{BASE}/categories", a, a.tech_a, json={"name": "Nope"}, headers=_new()
    )
    assert problem(refused)[0] == 403  # software.configure


async def test_merging_manufacturers_moves_their_titles_with_history(world: World) -> None:
    """REQ-SAM-003 AC1."""
    a = world.a
    survivor = await _manufacturer(world, a, f"Microsoft {uuid.uuid4().hex[:6]}")
    merged = await _manufacturer(world, a, f"MSFT {uuid.uuid4().hex[:6]}")
    moved = await _title(world, a, a.admin, manufacturer_id=merged["id"])
    assert moved.status_code == 201, moved.text
    done = await world.call(
        "POST",
        f"{BASE}/manufacturers/{survivor['id']}/merge",
        a,
        a.admin,
        json={"merged_id": merged["id"], "merged_version": merged["version"]},
        headers=CONSOLE,
    )
    assert done.status_code == 200, done.text
    assert done.json() == {"moved": 1}
    title = await world.call("GET", f"{BASE}/titles/{moved.json()['id']}", a, a.admin)
    assert title.json()["manufacturer_id"] == survivor["id"]
    history = await world.sql(
        "SELECT field, reason FROM field_changes WHERE tenant_id = $1 AND record_id = $2"
        " AND field = 'manufacturer_id'",
        a.tenant,
        uuid.UUID(moved.json()["id"]),
    )
    # The title's creation set it once; the merge records the move, with its reason.
    assert ("manufacturer_id", "software_manufacturers_merged") in {
        (h["field"], h["reason"]) for h in history
    }
    makers = await world.call("GET", f"{BASE}/manufacturers", a, a.admin)
    assert merged["id"] not in {m["id"] for m in makers.json()}  # merged ones left out
    assert problem(
        await world.call(
            "POST",
            f"{BASE}/manufacturers/{survivor['id']}/merge",
            a,
            a.admin,
            json={"merged_id": survivor["id"], "merged_version": survivor["version"]},
            headers=CONSOLE,
        )
    ) == (409, "software_merge_same")


async def _patched_together(
    world: World, org: Org, row: dict[str, Any], bodies: list[dict[str, Any]]
) -> list[int]:
    """Two PATCHes sent with the same If-Match while another connection holds the row's lock.

    Both requests reach the row before it is free, so without a lock on the write's read both
    would see the same version and both would win. Released, they run one after the other.
    """
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        tx = conn.transaction()
        await tx.start()
        await conn.execute(
            "SELECT 1 FROM software_titles WHERE id = $1 FOR UPDATE", uuid.UUID(row["id"])
        )
        sent = [
            asyncio.create_task(
                world.call(
                    "PATCH",
                    f"{BASE}/titles/{row['id']}",
                    org,
                    org.admin,
                    json=body,
                    headers=_match(row["version"]),
                )
            )
            for body in bodies
        ]
        await asyncio.sleep(1.0)  # both requests are now waiting on the row
        await tx.rollback()
        answers = await asyncio.gather(*sent)
    finally:
        await conn.close()
    return sorted(a.status_code for a in answers)


async def test_two_writes_at_the_same_version_give_one_success_and_one_conflict(
    world: World,
) -> None:
    """Lane B's #985 review: If-Match holds under concurrency (rule 5g), not only in sequence."""
    a = world.a
    made = await _title(world, a, a.admin)
    assert made.status_code == 201, made.text
    row = made.json()
    statuses = await _patched_together(
        world, a, row, [{"name": "First wins"}, {"name": "Second loses"}]
    )
    assert statuses == [200, 409]
    history = await world.sql(
        "SELECT record_version FROM field_changes WHERE tenant_id = $1 AND record_id = $2"
        " AND field = 'name' AND record_version > $3",
        a.tenant,
        uuid.UUID(row["id"]),
        row["version"],
    )
    # One change from the version both were sent with, never a second "from" the same one.
    assert [h["record_version"] for h in history] == [row["version"] + 1]


async def test_a_category_in_use_and_a_built_in_type_are_never_removed(world: World) -> None:
    """REQ-SAM-003 AC2, REQ-SAM-002."""
    a = world.a
    made = await world.call(
        "POST",
        f"{BASE}/categories",
        a,
        a.admin,
        json={"name": f"Graphics {uuid.uuid4().hex[:6]}"},
        headers=_new(),
    )
    assert made.status_code == 201, made.text
    category = made.json()
    used = await _title(world, a, a.admin, category_id=category["id"])
    assert used.status_code == 201, used.text
    refused = await world.call(
        "DELETE", f"{BASE}/categories/{category['id']}", a, a.admin,
        headers=_match(category["version"]),
    )  # fmt: skip
    assert problem(refused) == (409, "software_category_in_use")
    assert refused.json()["params"] == {"count": 1}
    built_in = (await _types(world, a))["managed"]
    gone = await world.call(
        "DELETE", f"{BASE}/types/{built_in['id']}", a, a.admin,
        headers=_match(built_in["version"]),
    )  # fmt: skip
    assert problem(gone) == (409, "software_type_built_in")


async def test_a_suite_holds_titles_but_never_another_suite(world: World) -> None:
    """REQ-SAM-004."""
    a = world.a
    suite = (await _title(world, a, a.admin, is_suite=True)).json()
    member = (await _title(world, a, a.admin)).json()
    other_suite = (await _title(world, a, a.admin, is_suite=True)).json()
    refused = await world.call(
        "PUT",
        f"{BASE}/titles/{suite['id']}/members",
        a,
        a.admin,
        json={"member_ids": [member["id"], other_suite["id"]]},
        headers=_match(suite["version"]),
    )
    assert refused.status_code == 422, refused.text
    assert {e["code"] for e in refused.json()["errors"]} == {"software_suite_in_suite"}
    done = await world.call(
        "PUT",
        f"{BASE}/titles/{suite['id']}/members",
        a,
        a.admin,
        json={"member_ids": [member["id"]]},
        headers=_match(suite["version"]),
    )
    assert done.status_code == 200, done.text
    assert done.json()["version"] == suite["version"] + 1
    # BID-045: the members read back by name; a title that isn't a suite has none.
    read = await world.call("GET", f"{BASE}/titles/{suite['id']}/members", a, a.admin)
    assert read.status_code == 200, read.text
    assert [(m["id"], m["name"]) for m in read.json()] == [(member["id"], member["name"])]
    plain = await world.call("GET", f"{BASE}/titles/{member['id']}/members", a, a.admin)
    assert plain.json() == []
    # A member in the trash drops out of the list; another tenant can't read the suite.
    gone = await world.call(
        "DELETE", f"{BASE}/titles/{member['id']}", a, a.admin, headers=_match(member["version"])
    )
    assert gone.status_code == 204, gone.text
    assert (
        await world.call("GET", f"{BASE}/titles/{suite['id']}/members", a, a.admin)
    ).json() == []
    other = await world.call("GET", f"{BASE}/titles/{suite['id']}/members", world.b, world.b.admin)
    assert other.status_code == 404, other.text


async def test_views_and_search_take_the_text_literally(world: World) -> None:
    a = world.a
    tag = uuid.uuid4().hex[:6]
    prohibited = (await _types(world, a))["prohibited"]
    await _title(world, a, a.admin, name=f"Torrent {tag}", type_id=prohibited["id"])
    await _title(world, a, a.admin, name=f"100% {tag}")
    found = await world.call("GET", f"{BASE}/titles", a, a.admin, params={"q": f"% {tag}"})
    assert [t["name"] for t in found.json()["items"]] == [f"100% {tag}"]  # % is literal
    shown = await world.call("GET", f"{BASE}/titles", a, a.admin,
                             params={"view": "prohibited", "q": tag})  # fmt: skip
    assert [t["name"] for t in shown.json()["items"]] == [f"Torrent {tag}"]


async def test_tenant_b_never_reads_or_changes_tenant_as_titles(world: World) -> None:
    """RLS on the catalogue (rule 5a): the API and the database both keep tenants apart."""
    a, b = world.a, world.b
    title = (await _title(world, a, a.admin)).json()
    assert (await world.call("GET", f"{BASE}/titles/{title['id']}", b, b.admin)).status_code == 404
    changed = await world.call(
        "PATCH", f"{BASE}/titles/{title['id']}", b, b.admin, json={"name": "Mine"},
        headers=_match(title["version"]),
    )  # fmt: skip
    assert changed.status_code == 404
    listed = await world.call("GET", f"{BASE}/titles", b, b.admin)
    assert title["id"] not in {t["id"] for t in listed.json()["items"]}
    # Inside B's tenant context none of A's catalogue rows exist, in any of the five tables, and
    # B cannot write a row for A (RLS forced; the app role never bypasses it).
    await _manufacturer(world, a, f"A maker {uuid.uuid4().hex[:6]}")
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        for table in TABLES:
            seen = await session.execute(
                text(f"SELECT count(*) FROM {table} WHERE tenant_id = :a"),  # noqa: S608 - fixed names
                {"a": a.tenant},
            )
            assert seen.scalar_one() == 0, table
    with pytest.raises(DBAPIError):
        async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
            await session.execute(
                text(
                    "INSERT INTO software_categories (id, tenant_id, name)"
                    " VALUES (:i, :a, 'Planted')"
                ),
                {"i": uuid.uuid4(), "a": a.tenant},
            )


async def test_the_port_answers_every_id_and_never_carries_cost(world: World) -> None:
    """Lane B's purchase order lines (#968): every ID back, in batches, gone and restricted."""
    a = world.a
    title = (await _title(world, a, a.admin, cost="5.00")).json()
    unknown = uuid.uuid4()
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        admin = await subject_for(session, a.tenant, a.admin)
        found = await software_title_refs(session, admin, [uuid.UUID(title["id"]), unknown])
        assert found[uuid.UUID(title["id"])].name == title["name"]
        assert not hasattr(found[uuid.UUID(title["id"])], "cost")
        assert found[unknown].gone
        requester = await subject_for(session, a.tenant, a.requester)
        hidden = await software_title_refs(session, requester, [uuid.UUID(title["id"])])
        assert hidden[uuid.UUID(title["id"])].restricted
