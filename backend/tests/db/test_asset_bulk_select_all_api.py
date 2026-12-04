"""Asset bulk jobs on "select all N" (REQ-AST-051, Release 1): the list's filter, not picked IDs.

- A job asked for with `all_matching` acts on exactly the assets the list shows for the same
  query (filter, search, view, tree node), resolved once at the start and frozen on the job.
- It goes through the list's own visibility: a technician narrowed by a fine-grained rule
  (ADR-053) never reaches an asset outside their rules, and another tenant's assets are never
  resolved (RLS).
- More than 1,000 matching is a 422 `asset_bulk_too_many` with the cap and how many matched, and
  no job is queued.
- The list's own total (`include_total`) is the N the screen offers: it matches the job's total.
- The audit entry says how the assets were chosen and how many matched.

Real PostgreSQL and Valkey on the incident world: every organisation is new (rule 5h).
"""

import json
import uuid
from typing import Any

import pytest

from app.modules.assets.service.bulk_jobs import run_asset_bulk_jobs
from tests.db import test_incidents_api
from tests.db.test_asset_bulk_merge_import_api import _run
from tests.db.test_assets_api import _add, _product
from tests.db.test_incidents_api import Org, World, problem
from tests.db.test_knowledge_api import _new
from tests.db.test_resource_access import _edition, _holding, _rule

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

BASE = "/assets"


def _by_product(product: str) -> dict[str, str]:
    """The list's query for one product's assets: the filter DSL, as the screen sends it."""
    return {"filter": json.dumps({"field": "product_id", "op": "eq", "value": product})}


async def _assets(world: World, org: Org, product: str, *sites: uuid.UUID) -> list[dict[str, Any]]:
    made = []
    for n, site in enumerate(sites):
        answer = await _add(
            world,
            org,
            {"name": f"Select all {n}", "product_id": product, "site_id": str(site)},
        )
        assert answer.status_code == 201, answer.text
        made.append(dict(answer.json()))
    return made


async def _all_matching(
    world: World,
    org: Org,
    user: uuid.UUID,
    params: dict[str, str],
    body: dict[str, Any],
) -> Any:  # noqa: ANN401 - httpx response
    return await world.call(
        "POST",
        f"{BASE}/bulk-jobs",
        org,
        user,
        params=params,
        json={"all_matching": True, **body},
        headers=_new(),
    )


async def _listed(world: World, org: Org, user: uuid.UUID, params: dict[str, str]) -> Any:  # noqa: ANN401 - JSON
    found = await world.call(
        "GET", BASE, org, user, params={**params, "include_total": "true", "limit": "200"}
    )
    assert found.status_code == 200, found.text
    return found.json()


async def test_a_filter_job_acts_on_exactly_the_filtered_assets(world: World) -> None:
    a = world.a
    product = await _product(world, a, "laptop", f"Select all {uuid.uuid4().hex[:6]}")
    chosen = await _assets(world, a, product, a.s1, a.s2, a.s1)
    other = await _product(world, a, "laptop", f"Not chosen {uuid.uuid4().hex[:6]}")
    (left_alone,) = await _assets(world, a, other, a.s1)
    query = _by_product(product)
    listed = await _listed(world, a, a.admin, query)
    started = await _all_matching(
        world, a, a.admin, query, {"action": "edit", "changes": {"location": "Shelf 7"}}
    )
    assert started.status_code == 202, started.text
    job = started.json()
    # The N the screen offers (the list's total) is the job's total.
    assert job["total"] == listed["estimated_total"] == len(chosen)
    await _run(world, run_asset_bulk_jobs)
    done = (await world.call("GET", f"{BASE}/bulk-jobs/{job['id']}", a, a.admin)).json()
    assert (done["status"], done["done_count"], done["skipped_count"]) == ("done", 3, 0)
    assert {r["id"] for r in done["results"]} == {x["id"] for x in chosen}
    # In the list's order (newest change first, then ID), as frozen at the start.
    assert [r["id"] for r in done["results"]] == [x["id"] for x in listed["items"]]
    rows = await world.sql(
        "SELECT id, location FROM assets WHERE tenant_id = $1 AND id = ANY($2::uuid[])",
        a.tenant,
        [uuid.UUID(x["id"]) for x in [*chosen, left_alone]],
    )
    located = {str(r["id"]): r["location"] for r in rows}
    assert all(located[x["id"]] == "Shelf 7" for x in chosen)
    assert located[left_alone["id"]] is None
    # The audit entry says how the assets were chosen and how many (codes and counts only).
    entries = await world.sql(
        "SELECT object_id, details FROM audit_entries"
        " WHERE tenant_id = $1 AND action = 'asset.bulk_started' AND object_id = $2",
        a.tenant,
        job["id"],
    )
    assert len(entries) == 1
    raw = entries[0]["details"]
    details = json.loads(raw) if isinstance(raw, str) else raw
    assert details == {"action": "edit", "all_matching": True, "matched": 3}


async def test_a_search_and_a_tree_node_choose_as_the_list_does(world: World) -> None:
    a = world.a
    serial = f"SA{uuid.uuid4().hex[:10].upper()}"
    product = await _product(world, a, "laptop", f"Search {serial}")
    made = await _add(
        world, a, {"name": "Searchable laptop", "product_id": product, "serial_number": serial}
    )
    assert made.status_code == 201, made.text
    found = made.json()
    await _assets(world, a, product, a.s1)  # same product, another serial: not searched for
    # The search and the tree node, both as the list takes them (`search`, `product_type`).
    query = {"search": serial, "product_type": found["product_type_id"]}
    listed = await _listed(world, a, a.admin, query)
    assert [x["id"] for x in listed["items"]] == [found["id"]]
    started = await _all_matching(world, a, a.admin, query, {"action": "delete"})
    assert started.status_code == 202, started.text
    assert started.json()["total"] == 1


async def test_a_narrowed_technician_never_reaches_assets_outside_their_rules(
    world: World,
) -> None:
    """ADR-053: the filter job resolves through the list's visibility, rules included."""
    a = world.a
    await _edition(world, a, "enterprise")
    product = await _product(world, a, "laptop", f"Narrowed {uuid.uuid4().hex[:6]}")
    near, far = await _assets(world, a, product, a.s1, a.s2)
    query = _by_product(product)
    grants = [("assets.view", "all"), ("assets.manage", "all")]
    async with _holding(world, a, a.requester, grants) as narrowed:
        made = await _rule(world, a, narrowed, "asset", {"site_ids": [str(a.s1)]})
        assert made.status_code == 201, made.text
        listed = await _listed(world, a, a.requester, query)
        assert [x["id"] for x in listed["items"]] == [near["id"]]
        started = await _all_matching(
            world, a, a.requester, query, {"action": "edit", "changes": {"location": "Mine"}}
        )
        assert started.status_code == 202, started.text
        assert started.json()["total"] == listed["estimated_total"] == 1
        await _run(world, run_asset_bulk_jobs)
        job = (
            await world.call("GET", f"{BASE}/bulk-jobs/{started.json()['id']}", a, a.requester)
        ).json()
        assert [r["id"] for r in job["results"]] == [near["id"]]
        assert far["id"] not in json.dumps(job)
        assert far["tag"] not in json.dumps(job)
    rows = await world.sql(
        "SELECT id, location FROM assets WHERE tenant_id = $1 AND id = ANY($2::uuid[])",
        a.tenant,
        [uuid.UUID(near["id"]), uuid.UUID(far["id"])],
    )
    located = {str(r["id"]): r["location"] for r in rows}
    assert located[near["id"]] == "Mine"
    assert located[far["id"]] is None


async def test_another_tenants_assets_are_never_resolved(world: World) -> None:
    """RLS: org B's "everything" never includes org A's assets, even by A's product ID."""
    a, b = world.a, world.b
    product = await _product(world, a, "laptop", f"Tenant A only {uuid.uuid4().hex[:6]}")
    await _assets(world, a, product, a.s1)
    query = _by_product(product)
    refused = await _all_matching(world, b, b.admin, query, {"action": "delete"})
    # Nothing matches in B: nothing to queue (a field problem, no job).
    assert refused.status_code == 422, refused.text
    jobs = await world.sql(
        "SELECT count(*) AS n FROM asset_bulk_jobs WHERE tenant_id = $1", b.tenant
    )
    assert jobs[0]["n"] == 0
    assert (await _listed(world, b, b.admin, query))["estimated_total"] == 0


async def test_over_the_cap_is_a_422_with_the_count_and_no_job(world: World) -> None:
    a = world.a
    product = await _product(world, a, "laptop", f"Over cap {uuid.uuid4().hex[:6]}")
    (seed,) = await _assets(world, a, product, a.s1)
    # 1,000 more like the seed, by SQL (the API would take minutes): 1,001 in all.
    await world.sql(
        "INSERT INTO assets (tenant_id, id, name, product_id, product_type_id, state_id,"
        " serial_number, updated_at)"
        " SELECT tenant_id, gen_random_uuid(), 'Over cap ' || n, product_id, product_type_id,"
        "   state_id, 'CAP-' || n || '-' || $3, now() - make_interval(secs => n)"
        " FROM assets, generate_series(1, 1000) AS n WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(seed["id"]),
        uuid.uuid4().hex[:8],
    )
    query = _by_product(product)
    before = await world.sql(
        "SELECT count(*) AS n FROM asset_bulk_jobs WHERE tenant_id = $1", a.tenant
    )
    refused = await _all_matching(world, a, a.admin, query, {"action": "delete"})
    assert problem(refused) == (422, "asset_bulk_too_many")
    assert refused.json()["params"] == {"max": 1000, "count": 1001}
    after = await world.sql(
        "SELECT count(*) AS n FROM asset_bulk_jobs WHERE tenant_id = $1", a.tenant
    )
    assert after[0]["n"] == before[0]["n"]  # no job, nothing cut short
    assert (await _listed(world, a, a.admin, query))["estimated_total"] == 1001


async def test_picked_ids_and_all_matching_together_are_refused(world: World) -> None:
    a = world.a
    product = await _product(world, a, "laptop", f"Both {uuid.uuid4().hex[:6]}")
    (one,) = await _assets(world, a, product, a.s1)
    refused = await _all_matching(
        world, a, a.admin, _by_product(product), {"action": "delete", "asset_ids": [one["id"]]}
    )
    assert refused.status_code == 422, refused.text
    assert {e["field"].removeprefix("body.") for e in refused.json()["errors"]} == {"asset_ids"}
    # Neither is refused too: a job needs assets.
    empty = await world.call(
        "POST", f"{BASE}/bulk-jobs", a, a.admin, json={"action": "delete"}, headers=_new()
    )
    assert empty.status_code == 422, empty.text
    # Bulk is for those who manage assets, filter or not.
    assert (
        problem(
            await _all_matching(world, a, a.requester, _by_product(product), {"action": "delete"})
        )[0]
        == 403
    )


async def test_one_idempotency_key_never_replays_onto_another_filter(world: World) -> None:
    """The query string chooses the assets, so it is part of the key's fingerprint (lane B).

    The same key and body with the same filter replays the first job; with another filter it is
    refused (`idempotency_key_reused`), never the first job answered for the other assets.
    """
    a = world.a
    first = await _product(world, a, "laptop", f"Key one {uuid.uuid4().hex[:6]}")
    second = await _product(world, a, "laptop", f"Key two {uuid.uuid4().hex[:6]}")
    await _assets(world, a, first, a.s1)
    await _assets(world, a, second, a.s1)
    key = _new()
    body = {"all_matching": True, "action": "edit", "changes": {"location": "Shelf 9"}}

    async def start(product: str) -> Any:  # noqa: ANN401 - httpx response
        return await world.call(
            "POST",
            f"{BASE}/bulk-jobs",
            a,
            a.admin,
            params=_by_product(product),
            json=body,
            headers=key,
        )

    made = await start(first)
    assert made.status_code == 202, made.text
    again = await start(first)
    assert (again.status_code, again.json()["id"]) == (202, made.json()["id"])
    other = await start(second)
    assert other.status_code == 422, other.text
    assert other.json()["code"] == "idempotency_key_reused"
