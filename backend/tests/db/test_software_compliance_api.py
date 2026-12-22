"""Licence compliance and downgrade rights (WP-065 L5; REQ-SAM-014, -015; 0281). Real Postgres.

Computed live: 5 installed and 3 allowed is under-licensed by 2 (AC1), imported or not; a site
counts its own licences and the organisation's, never another site's (AC3); a downgrade right
lets a licence cover another title, taking one seat of its own cap (the coordinator, 12-21);
the overview stays one query at ~1,000 titles and 10,000 installations.
"""

import time
import uuid
from typing import Any

import pytest

from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import CONSOLE, Org, World, field_codes, problem
from tests.db.test_software_installations_api import (
    _allocate,
    _asset,
    _install,
    _seats,
)
from tests.db.test_software_licences_api import _match, _title, _types
from tooling import timing

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world"]  # the fixtures, re-used

BASE = "/software"
OVERVIEW_SECONDS = 1.0  # one page of the overview at ~1,000 titles x 10,000 installations


async def _compliance(world: World, org: Org, title: str, **params: str) -> dict[str, Any]:
    found = await world.call(
        "GET", f"{BASE}/titles/{title}/compliance", org, org.tech_a, params=params
    )
    assert found.status_code == 200, found.text
    return dict(found.json())


async def test_five_installed_three_allowed_is_under_licensed_by_two(world: World) -> None:
    """REQ-SAM-015 AC1; imported installations count too (the coordinator, 12-21)."""
    a = world.a
    title = (await _title(world, a))["id"]
    await _seats(world, a, title, 3)
    for _ in range(4):
        await _install(world, a, (await _asset(world, a))["id"], title)
    imported = await _asset(world, a)
    await world.sql(
        "INSERT INTO software_installations (id, tenant_id, asset_id, title_id, source)"
        " VALUES ($1, $2, $3, $4, 'import')",
        uuid.uuid4(),
        a.tenant,
        uuid.UUID(imported["id"]),
        uuid.UUID(title),
    )
    found = await _compliance(world, a, title)
    assert (found["status"], found["installed"], found["allowed"], found["gap"]) == (
        "under_licensed", 5, 3, 2,
    )  # fmt: skip


async def test_a_site_counts_its_own_licences_and_the_organisations_only(world: World) -> None:
    """REQ-SAM-015 AC3."""
    a = world.a
    title = (await _title(world, a))["id"]
    await _seats(world, a, title, 2)  # organisation-wide
    await _seats(world, a, title, 3, org_wide=False, site_id=str(a.s1))
    for _ in range(2):
        await _install(world, a, (await _asset(world, a, site_id=str(a.s2)))["id"], title)
    s1 = await _compliance(world, a, title, site_id=str(a.s1))
    s2 = await _compliance(world, a, title, site_id=str(a.s2))
    assert (s1["allowed"], s1["installed"], s1["status"]) == (5, 0, "over_licensed")
    assert (s2["allowed"], s2["installed"], s2["status"]) == (2, 2, "compliant")  # not S1's 3


async def test_a_downgrade_right_covers_another_title_taking_one_own_seat(world: World) -> None:
    """REQ-SAM-014 AC1/AC2; one seat of the giving licence's own cap (the coordinator)."""
    a = world.a
    new, old = (await _title(world, a))["id"], (await _title(world, a))["id"]
    licence = await _seats(world, a, new, 2)
    earlier = (await _install(world, a, (await _asset(world, a))["id"], old)).json()
    refused = await _allocate(world, a, licence, earlier["id"])
    assert field_codes(refused) == {"licence_id": "software_licence_other_title"}
    seen = await world.call("GET", f"{BASE}/licences/{licence}", a, a.admin)
    given = await world.call(
        "PUT", f"{BASE}/licences/{licence}/rights", a, a.admin, json={"title_ids": [old]},
        headers={"If-Match": seen.headers["etag"], **CONSOLE},
    )  # fmt: skip
    assert given.status_code == 200, given.text
    assert (await _allocate(world, a, licence, earlier["id"])).status_code == 201
    rights = (await world.call("GET", f"{BASE}/licences/{licence}/rights", a, a.admin)).json()
    assert (rights["title_ids"], rights["allocated_to_downgrades"]) == ([old], 1)
    newer = (await _install(world, a, (await _asset(world, a))["id"], new)).json()
    assert (await _allocate(world, a, licence, newer["id"])).status_code == 201
    third = (await _install(world, a, (await _asset(world, a))["id"], new)).json()
    full = await _allocate(world, a, licence, third["id"])
    assert problem(full) == (409, "software_licence_full")  # 2 seats: 1 downgrade + 1 own
    assert (await _compliance(world, a, old))["allowed"] == 1
    assert (await _compliance(world, a, new))["allowed"] == 1  # its 2, minus the one given away
    in_use = await world.call(
        "PUT", f"{BASE}/licences/{licence}/rights", a, a.admin, json={"title_ids": []},
        headers={"If-Match": given.headers["etag"], **CONSOLE},
    )  # fmt: skip
    assert problem(in_use) == (409, "software_licence_right_in_use")


async def _give(world: World, org: Org, licence: str, titles: list[str]) -> None:
    seen = await world.call("GET", f"{BASE}/licences/{licence}", org, org.admin)
    given = await world.call(
        "PUT", f"{BASE}/licences/{licence}/rights", org, org.admin, json={"title_ids": titles},
        headers={"If-Match": seen.headers["etag"], **CONSOLE},
    )  # fmt: skip
    assert given.status_code == 200, given.text


async def test_a_site_counts_only_the_downgrade_seats_crossing_in_its_own_pool(
    world: World,
) -> None:
    """REQ-SAM-014 with REQ-SAM-015 AC3 (lane B's #1049 review): both titles, per site.

    S1's own licence for `new` (2 seats) gives one seat to `old` on S1; S2 has only an
    organisation-wide licence for `new` (3). S2 never sees S1's crossing, on either title.
    """
    a = world.a
    new, old = (await _title(world, a))["id"], (await _title(world, a))["id"]
    s1_licence = await _seats(world, a, new, 2, org_wide=False, site_id=str(a.s1))
    await _seats(world, a, new, 3)  # organisation-wide
    await _give(world, a, s1_licence, [old])
    on_s1 = await _install(world, a, (await _asset(world, a, site_id=str(a.s1)))["id"], old)
    assert (await _allocate(world, a, s1_licence, on_s1.json()["id"])).status_code == 201
    await _install(world, a, (await _asset(world, a, site_id=str(a.s2)))["id"], new)
    s1_new = await _compliance(world, a, new, site_id=str(a.s1))
    s1_old = await _compliance(world, a, old, site_id=str(a.s1))
    s2_new = await _compliance(world, a, new, site_id=str(a.s2))
    s2_old = await _compliance(world, a, old, site_id=str(a.s2))
    assert (s1_new["allowed"], s1_new["installed"]) == (4, 0)  # 2 + 3, minus the one given
    assert (s1_old["allowed"], s1_old["installed"], s1_old["status"]) == (1, 1, "compliant")
    assert (s2_new["allowed"], s2_new["installed"], s2_new["status"]) == (3, 1, "over_licensed")
    assert (s2_old["allowed"], s2_old["installed"]) == (0, 0)  # S1's seat never reaches S2
    whole_old = await _compliance(world, a, old)
    assert (whole_old["allowed"], whole_old["installed"]) == (1, 1)


async def test_an_expired_licence_gives_no_downgrade_seats(world: World) -> None:
    """Lane B's #1049 review: an expired giver neither lowers `allowed` below 0 nor covers.

    Before the fix the giving title showed 0 allowed (clamped in Python) yet sat under the
    under-licensed filter at -1: the list and the row disagreed.
    """
    a = world.a
    new, old = (await _title(world, a))["id"], (await _title(world, a))["id"]
    licence = await _seats(world, a, new, 1)
    await _give(world, a, licence, [old])
    held = (await _install(world, a, (await _asset(world, a))["id"], old)).json()
    assert (await _allocate(world, a, licence, held["id"])).status_code == 201
    await world.sql(
        "UPDATE software_licences SET expires_on = current_date - 1"
        " WHERE tenant_id = $1 AND id = $2",
        a.tenant, uuid.UUID(licence),
    )  # fmt: skip
    gave = await _compliance(world, a, new)
    assert (gave["allowed"], gave["installed"], gave["status"]) == (0, 0, "compliant")
    covered = await _compliance(world, a, old)
    assert (covered["allowed"], covered["installed"], covered["status"]) == (
        0, 1, "under_licensed",
    )  # fmt: skip
    under = await world.call(
        "GET", f"{BASE}/compliance", a, a.tech_a, params={"status": "under_licensed"}
    )
    listed = {i["title_id"] for i in under.json()["items"]}
    assert old in listed
    assert new not in listed


async def test_the_rights_answer_carries_the_licence_version(world: World) -> None:
    """Lane B's #1049 review: an open dialog saves again after a rights change (no 409)."""
    a = world.a
    new, old = (await _title(world, a))["id"], (await _title(world, a))["id"]
    licence = await _seats(world, a, new, 1)
    seen = await world.call("GET", f"{BASE}/licences/{licence}", a, a.admin)
    given = await world.call(
        "PUT", f"{BASE}/licences/{licence}/rights", a, a.admin, json={"title_ids": [old]},
        headers={"If-Match": seen.headers["etag"], **CONSOLE},
    )  # fmt: skip
    assert given.headers["etag"] == f'"{given.json()["version"]}"'
    again = await world.call(
        "PUT", f"{BASE}/licences/{licence}/rights", a, a.admin, json={"title_ids": []},
        headers=_match(given.json()["version"]),
    )  # fmt: skip
    assert again.status_code == 200, again.text
    read = await world.call("GET", f"{BASE}/licences/{licence}/rights", a, a.admin)
    assert read.json()["version"] == again.json()["version"]


async def test_a_licence_holding_seats_cannot_be_trashed(world: World) -> None:
    """Lane B's #1016 review: never a trashed licence still counted by installations."""
    a = world.a
    title = (await _title(world, a))["id"]
    licence = await _seats(world, a, title, 2)
    held = (await _install(world, a, (await _asset(world, a))["id"], title)).json()
    assert (await _allocate(world, a, licence, held["id"])).status_code == 201
    seen = (await world.call("GET", f"{BASE}/licences/{licence}", a, a.admin)).json()
    refused = await world.call(
        "DELETE", f"{BASE}/licences/{licence}", a, a.admin, headers=_match(seen["version"])
    )
    assert problem(refused) == (409, "software_licence_allocated")
    assert refused.json()["params"]["count"] == 1


async def test_the_overview_filters_by_status_and_reads_live(world: World) -> None:
    a = world.a
    title = (await _title(world, a))["id"]
    await _seats(world, a, title, 1)
    for _ in range(2):
        await _install(world, a, (await _asset(world, a))["id"], title)
    under = await world.call(
        "GET", f"{BASE}/compliance", a, a.tech_a, params={"status": "under_licensed"}
    )
    assert title in {i["title_id"] for i in under.json()["items"]}
    await _seats(world, a, title, 1)  # a second licence: now compliant at once (AC2: live)
    compliant = await world.call(
        "GET", f"{BASE}/compliance", a, a.tech_a, params={"status": "compliant"}
    )
    assert title in {i["title_id"] for i in compliant.json()["items"]}


async def test_rights_are_isolated_per_tenant(world: World) -> None:
    a, b = world.a, world.b
    new, old = (await _title(world, a))["id"], (await _title(world, a))["id"]
    licence = await _seats(world, a, new, 1)
    seen = await world.call("GET", f"{BASE}/licences/{licence}", a, a.admin)
    await world.call(
        "PUT", f"{BASE}/licences/{licence}/rights", a, a.admin, json={"title_ids": [old]},
        headers={"If-Match": seen.headers["etag"], **CONSOLE},
    )  # fmt: skip
    theirs = await world.call("GET", f"{BASE}/licences/{licence}/rights", b, b.admin)
    assert theirs.status_code == 404, theirs.text
    rows = await world.sql(
        "SELECT count(*) AS n FROM software_licence_rights WHERE tenant_id = $1", b.tenant
    )
    assert rows[0]["n"] == 0


@pytest.mark.timing
async def test_the_overview_stays_fast_at_a_thousand_titles(world: World) -> None:
    """One query per screen (the coordinator, 12-21): ~1,000 titles x 10,000 installations."""
    a = world.a
    sample = await _title(world, a)
    assets = [uuid.UUID((await _asset(world, a))["id"]) for _ in range(10)]
    volume = uuid.UUID((await _types(world, a))["volume"]["id"])
    stamp = uuid.uuid4().hex[:6]
    await world.sql(
        "INSERT INTO software_titles (id, tenant_id, name, type_id)"
        " SELECT gen_random_uuid(), $1, $2 || '-' || g, $3 FROM generate_series(1, 1000) g",
        a.tenant, f"Bulk {stamp}", uuid.UUID(sample["type_id"]),
    )  # fmt: skip
    await world.sql(
        "INSERT INTO software_installations (id, tenant_id, asset_id, title_id, source)"
        " SELECT gen_random_uuid(), $1, asset, t.id, 'import'"
        " FROM software_titles t CROSS JOIN unnest($2::uuid[]) AS asset"
        " WHERE t.tenant_id = $1 AND t.name LIKE $3",
        a.tenant, assets, f"Bulk {stamp}-%",
    )  # fmt: skip
    await world.sql(
        "INSERT INTO software_licences (id, tenant_id, display_id, title_id, licence_type_id,"
        " quantity) SELECT gen_random_uuid(), $1, 'B' || $2 || '-' || row_number() OVER (), t.id,"
        " $3, 8 FROM software_titles t WHERE t.tenant_id = $1 AND t.name LIKE $4",
        a.tenant, stamp, volume, f"Bulk {stamp}-%",
    )  # fmt: skip
    await world.call("GET", f"{BASE}/compliance", a, a.admin)  # warm the plan
    started = time.perf_counter()
    page = await world.call("GET", f"{BASE}/compliance", a, a.admin)
    took = time.perf_counter() - started
    assert page.status_code == 200, page.text
    assert len(page.json()["items"]) == 50
    timing.record("software_compliance_overview_1k", {"seconds": round(took, 3)})
    assert took < timing.limit(OVERVIEW_SECONDS), f"the overview took {took:.2f}s"
