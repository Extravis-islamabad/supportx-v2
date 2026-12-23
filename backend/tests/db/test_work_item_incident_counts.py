"""Work items' incident_counts port, for lane B's vendor scorecards (D-229, WP-065 B8).

Real PostgreSQL through the application's own tenant session (supportx_app, never a superuser,
so RLS applies: lane C's condition 4). Records are made through the API; the fields a scorecard
reads (raised time, status, SLA outcome) and the asset links are then set by SQL, so each case
is exact. Agreed with lanes B and C on 2026-12-23:

- incidents raised in the half-open window [since, until); deleted, merged and converted ones
  never count; a canceled one counts in `total` only;
- once per group, whichever of its items an incident is linked to; only live links count;
- `with_sla` = the resolution SLA met or breached; `resolved_within_sla` = resolved and met;
- every key answered; another tenant's incidents never counted;
- linear with no planner statistics (#1053), a bounded input, and one big group chunked
  inside the port without counting an incident twice.
"""

import random
import time
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any  # JSON bodies

import pytest

from app.core.tenancy import TenantContext
from app.modules.work_items import (
    CountsRefused,
    IncidentCount,
    incident_counts,
    incident_counts_by_group,
)
from app.modules.work_items.service import incident_counts as counts_service
from app.modules.work_items.service.incident_counts import MAX_ITEMS, ItemRef
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import Org, World
from tooling import timing

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixtures, used by name

SINCE = datetime(2026, 1, 1, tzinfo=UTC)
UNTIL = datetime(2026, 4, 1, tzinfo=UTC)
INSIDE = datetime(2026, 2, 15, tzinfo=UTC)
VOLUME = 12_000  # above 2 x CHUNK: three link chunks and three record chunks
COUNTS_SECONDS = 1.0  # one scorecard's call at 12,000 assets x 12,000 linked incidents


async def _incident(
    world: World,
    org: Org,
    *,
    assets: Sequence[uuid.UUID] = (),
    cis: Sequence[uuid.UUID] = (),
    raised: datetime = INSIDE,
    status: tuple[str, str] | None = None,
    sla: str | None = None,
    breached: bool = False,
) -> dict[str, Any]:
    made = await world.create(org, org.admin)
    item = uuid.UUID(made["id"])
    await world.sql(
        "UPDATE work_items SET created_at = $2, resolution_sla_state = $3,"
        " resolution_breached = $4 WHERE id = $1",
        item, raised, sla, breached,
    )  # fmt: skip
    if status is not None:
        await world.sql(
            "UPDATE work_items SET status = $2, status_category = $3 WHERE id = $1",
            item, *status,
        )  # fmt: skip
    for asset in assets:
        await _link(world, org, "work_item_assets", "asset_id", item, asset)
    for ci in cis:
        await _link(world, org, "work_item_cis", "ci_id", item, ci)
    return made


async def _link(
    world: World, org: Org, table: str, column: str, item: uuid.UUID, ref: uuid.UUID
) -> None:
    # Work items name an asset or CI by ID only (no foreign key to either), so a bare ID is a
    # real link as far as this port is concerned.
    await world.sql(
        f"INSERT INTO {table} (id, tenant_id, work_item_id, {column})"  # noqa: S608 - test names
        " VALUES (gen_random_uuid(), $1, $2, $3)",
        org.tenant, item, ref,
    )  # fmt: skip


async def _by_group(
    world: World, org: Org, groups: dict[Any, list[tuple[Any, uuid.UUID]]], **window: datetime
) -> dict[Any, IncidentCount]:
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        return await incident_counts_by_group(
            session, groups, window.get("since", SINCE), window.get("until", UNTIL)
        )


async def test_a_group_counts_an_incident_once_whichever_items_it_is_on(world: World) -> None:
    a = world.a
    laptop, server, router = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    await _incident(world, a, assets=[laptop, server])  # two covered assets, one incident
    await _incident(world, a, assets=[laptop], cis=[router])  # an asset and a CI
    await _incident(world, a, cis=[router])
    found = await _by_group(
        world, a, {"vendor": [("asset", laptop), ("asset", server), ("ci", router)]}
    )
    assert found["vendor"].total == 3  # not 5: each incident once for the vendor


async def test_an_incident_on_items_in_different_chunks_still_counts_once(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Lane B: a warranty contract over >10,000 laptops is one group, chunked inside the port."""
    monkeypatch.setattr(counts_service, "CHUNK", 2)  # links and records in chunks of 2
    a = world.a
    items = [uuid.uuid4() for _ in range(5)]
    await _incident(world, a, assets=[items[0], items[4]])  # first and last chunk: once
    await _incident(world, a, assets=[items[1], items[2]])  # across a chunk edge: once
    await _incident(world, a, assets=[items[3]], status=("resolved", "resolved"), sla="met")
    found = await _by_group(world, a, {"vendor": [("asset", x) for x in items]})
    assert found["vendor"] == IncidentCount(total=3, resolved=1, with_sla=1, resolved_within_sla=1)


async def test_every_key_is_answered_and_the_same_incident_counts_in_each_group(
    world: World,
) -> None:
    a = world.a
    shared, own = uuid.uuid4(), uuid.uuid4()
    await _incident(world, a, assets=[shared])
    await _incident(world, a, assets=[own])
    found = await _by_group(
        world,
        a,
        {"first": [("asset", shared)], "second": [("asset", shared), ("asset", own)], "none": []},
    )
    assert found["first"].total == 1
    assert found["second"].total == 2
    assert found["none"] == IncidentCount()


async def test_the_window_is_half_open_on_the_time_raised(world: World) -> None:
    a = world.a
    asset = uuid.uuid4()
    await _incident(world, a, assets=[asset], raised=SINCE)  # counted: the window's start
    await _incident(world, a, assets=[asset], raised=UNTIL)  # not: the next period's start
    await _incident(world, a, assets=[asset], raised=SINCE - timedelta(microseconds=1))
    found = await _by_group(world, a, {"v": [("asset", asset)]})
    assert found["v"].total == 1
    nxt = await _by_group(
        world, a, {"v": [("asset", asset)]}, since=UNTIL, until=UNTIL + timedelta(days=90)
    )
    assert nxt["v"].total == 1  # the boundary incident, in exactly one period


async def test_deleted_merged_converted_and_unlinked_never_count(world: World) -> None:
    a = world.a
    asset = uuid.uuid4()
    gone = await _incident(world, a, assets=[asset])
    await world.sql("UPDATE work_items SET deleted_at = now() WHERE id = $1", uuid.UUID(gone["id"]))
    await _incident(world, a, assets=[asset], status=("merged", "closed"))
    await _incident(world, a, assets=[asset], status=("converted", "closed"))
    unlinked = await _incident(world, a, assets=[asset])
    await world.sql(
        "UPDATE work_item_assets SET deleted_at = now() WHERE work_item_id = $1",
        uuid.UUID(unlinked["id"]),
    )
    canceled = await _incident(world, a, assets=[asset], status=("canceled", "canceled"))
    found = await _by_group(world, a, {"v": [("asset", asset)]})
    assert found["v"] == IncidentCount(total=1, resolved=0, with_sla=0, resolved_within_sla=0)
    assert canceled  # the one counted: in total, never as resolved


async def test_resolved_and_the_resolution_sla_outcome(world: World) -> None:
    a = world.a
    asset = uuid.uuid4()
    resolved, closed = ("resolved", "resolved"), ("closed", "closed")
    await _incident(world, a, assets=[asset], status=resolved, sla="met")  # within
    await _incident(world, a, assets=[asset], status=closed, sla="met")  # within
    await _incident(world, a, assets=[asset], status=closed, sla="breached", breached=True)
    await _incident(world, a, assets=[asset], sla="breached", breached=True)  # open: a miss
    # A met target that breached on the way (belt and braces: lane C) is not "within".
    await _incident(world, a, assets=[asset], status=resolved, sla="met", breached=True)
    for undecided in ("running", "warning", "paused"):  # no outcome yet: left out
        await _incident(world, a, assets=[asset], sla=undecided)
    await _incident(world, a, assets=[asset], status=closed, sla="stopped")  # no verdict
    await _incident(world, a, assets=[asset], status=closed)  # no SLA at all
    found = await _by_group(world, a, {"v": [("asset", asset)]})
    assert found["v"] == IncidentCount(total=10, resolved=6, with_sla=5, resolved_within_sla=2)


async def test_another_tenants_incidents_are_never_counted(world: World) -> None:
    a, b = world.a, world.b
    asset = uuid.uuid4()  # the same ID in both tenants: only RLS keeps them apart
    await _incident(world, a, assets=[asset])
    await _incident(world, b, assets=[asset])
    await _incident(world, b, assets=[asset])
    assert (await _by_group(world, a, {"v": [("asset", asset)]}))["v"].total == 1
    assert (await _by_group(world, b, {"v": [("asset", asset)]}))["v"].total == 2


async def test_the_per_item_form_answers_each_item(world: World) -> None:
    a = world.a
    laptop, router, idle = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    await _incident(world, a, assets=[laptop], cis=[router])
    await _incident(world, a, assets=[laptop])
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        found = await incident_counts(
            session, [("asset", laptop), ("ci", router), ("asset", idle), ("ci", laptop)],
            SINCE, UNTIL,
        )  # fmt: skip
    assert found[("asset", laptop)].total == 2
    assert found[("ci", router)].total == 1
    assert found[("asset", idle)] == IncidentCount()
    assert found[("ci", laptop)] == IncidentCount()  # the kind matters, not just the ID


async def test_a_bounded_input_and_a_real_window(world: World) -> None:
    a = world.a
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        too_many: dict[str, list[ItemRef]] = {
            "v": [("asset", uuid.uuid4()) for _ in range(MAX_ITEMS + 1)]
        }
        with pytest.raises(CountsRefused) as refused:
            await incident_counts_by_group(session, too_many, SINCE, UNTIL)
        assert refused.value.reason == "too_many_items"
        with pytest.raises(CountsRefused) as empty:
            await incident_counts_by_group(session, {"v": []}, UNTIL, SINCE)
        assert empty.value.reason == "empty_window"
        wrong: Any = {"v": [("printer", uuid.uuid4())]}  # a kind the type would refuse
        with pytest.raises(CountsRefused) as kind:
            await incident_counts_by_group(session, wrong, SINCE, UNTIL)
        assert kind.value.reason == "unknown_kind"


@pytest.mark.timing
async def test_one_scorecard_stays_fast_without_planner_statistics(world: World) -> None:
    """12,000 covered assets and 12,000 linked incidents (3 link and 3 record chunks), queried
    before any ANALYZE (#1053; the coordinator: chunking must stay fast at volume)."""
    a = world.a
    sample = await world.create(a, a.admin)
    assets = [uuid.uuid4() for _ in range(VOLUME)]
    stamp = uuid.uuid4().hex[:6]
    # Copies of a real incident (every NOT NULL column as the API filled it), each linked to one
    # of the assets, in one statement (the links' foreign key is checked at its end).
    columns = [
        r["column_name"]
        for r in await world.sql(
            "SELECT column_name FROM information_schema.columns"
            " WHERE table_name = 'work_items' AND table_schema = 'public'"
            " AND is_generated = 'NEVER'"
            " AND column_name NOT IN ('id', 'display_id', 'display_number', 'created_at')"
        )
    ]
    listed = ", ".join(columns)
    base = random.randrange(10**9, 2 * 10**9)  # noqa: S311 - free display numbers, not security
    # Column names come from the catalogue and every value is bound.
    copy = (
        "WITH made AS MATERIALIZED (SELECT gen_random_uuid() AS id, g"  # noqa: S608
        " FROM generate_series(1, $6) g),"
        f" copied AS (INSERT INTO work_items (id, display_id, display_number, created_at, {listed})"
        f" SELECT m.id, 'BULK-{stamp}-' || m.g, $4 + m.g, $2, {listed}"
        " FROM made m, work_items s WHERE s.id = $1)"
        " INSERT INTO work_item_assets (id, tenant_id, work_item_id, asset_id)"
        " SELECT gen_random_uuid(), $3, m.id, ($5::uuid[])[m.g] FROM made m"
    )
    await world.sql(copy, uuid.UUID(sample["id"]), INSIDE, a.tenant, base, assets, VOLUME)
    groups = {"vendor": [("asset", x) for x in assets]}
    await _by_group(world, a, groups)  # warm the connection, not the statistics
    started = time.perf_counter()
    found = await _by_group(world, a, groups)
    took = time.perf_counter() - started
    assert found["vendor"].total == VOLUME
    timing.record("work_items_incident_counts_12k", {"seconds": round(took, 3)})
    assert took < timing.limit(COUNTS_SECONDS), f"the counts took {took:.2f}s"
