"""Work items' worklog_minutes port, for lane B's contract entitlements (WP-065 B6; REQ-CON-009).

Real PostgreSQL through the application's own tenant session (supportx_app, never a superuser,
so RLS applies). Records are made through the API; worklogs are then written by SQL, so each case
is exact. Agreed with lane C on 2026-12-24:

- the worklogs' own minutes, summed; not deleted, not drafts, on live work items;
- whole in the half-open window [since, until) their start falls in, never split;
- all time by default, billable only when asked;
- every requested ID answered (0 when none), duplicates once; another tenant's never counted;
- timezone-aware, non-empty windows only; a bounded input, chunked inside;
- linear with no planner statistics (#1053);
- `visible_incidents` names only the incidents the person may see (the list's own scope).
"""

import random
import time
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any  # JSON bodies

import pytest

from app.core.tenancy import TenantContext
from app.modules.identity_access import subject_for
from app.modules.work_items import MinutesRefused, visible_incidents, worklog_minutes
from app.modules.work_items.service import visible_incidents as visible_service
from app.modules.work_items.service import worklog_minutes as minutes_service
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import Org, World
from tooling import timing

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixtures, used by name

SINCE = datetime(2026, 1, 1, tzinfo=UTC)
UNTIL = datetime(2026, 4, 1, tzinfo=UTC)
INSIDE = datetime(2026, 2, 15, 9, tzinfo=UTC)
MINUTES_SECONDS = 1.0  # one call at 12,000 work items x 24,000 worklogs


async def _item(world: World, org: Org) -> uuid.UUID:
    made: dict[str, Any] = await world.create(org, org.admin)
    return uuid.UUID(made["id"])


async def _log(
    world: World,
    org: Org,
    item: uuid.UUID,
    minutes: int,
    *,
    started: datetime = INSIDE,
    draft: bool = False,
    billable: bool = False,
    deleted: bool = False,
) -> None:
    await world.sql(
        "INSERT INTO work_item_worklogs (id, tenant_id, work_item_id, owner_id, worklog_type,"
        " started_at, ended_at, minutes, draft, billable, deleted_at)"
        " VALUES (gen_random_uuid(), $1, $2, $3, 'fix', $4, $5, $6, $7, $8,"
        " CASE WHEN $9 THEN now() END)",
        org.tenant, item, org.admin, started, started + timedelta(minutes=minutes), minutes,
        draft, billable, deleted,
    )  # fmt: skip


async def _minutes(
    world: World,
    org: Org,
    ids: list[uuid.UUID],
    **kw: Any,  # noqa: ANN401 - window, flags
) -> dict[uuid.UUID, int]:
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        return await worklog_minutes(
            session, ids, kw.pop("since", SINCE), kw.pop("until", UNTIL), **kw
        )


async def test_two_hours_on_a_linked_incident_are_120_minutes(world: World) -> None:
    a = world.a
    item, idle = await _item(world, a), await _item(world, a)
    await _log(world, a, item, 90)
    await _log(world, a, item, 30)
    assert await _minutes(world, a, [item, idle, item]) == {item: 120, idle: 0}


async def test_drafts_deleted_worklogs_and_deleted_items_never_count(world: World) -> None:
    a = world.a
    item, gone = await _item(world, a), await _item(world, a)
    await _log(world, a, item, 60)
    await _log(world, a, item, 45, draft=True)  # a timer saved at resolve: not confirmed time
    await _log(world, a, item, 30, deleted=True)
    await _log(world, a, gone, 60)
    await world.sql("UPDATE work_items SET deleted_at = now() WHERE id = $1", gone)
    assert await _minutes(world, a, [item, gone]) == {item: 60, gone: 0}


async def test_a_worklog_counts_whole_in_the_window_its_start_falls_in(world: World) -> None:
    a = world.a
    item = await _item(world, a)
    await _log(world, a, item, 120, started=SINCE)  # counted: the window's start
    # Starts an hour before the next window and runs into it: counted whole here, never split.
    await _log(world, a, item, 120, started=UNTIL - timedelta(hours=1))
    await _log(world, a, item, 60, started=UNTIL)  # the next window's
    await _log(world, a, item, 60, started=SINCE - timedelta(microseconds=1))
    assert await _minutes(world, a, [item]) == {item: 240}
    later = await _minutes(world, a, [item], since=UNTIL, until=UNTIL + timedelta(days=90))
    assert later == {item: 60}


async def test_billable_only_when_asked(world: World) -> None:
    a = world.a
    item = await _item(world, a)
    await _log(world, a, item, 50, billable=True)
    await _log(world, a, item, 70)
    assert await _minutes(world, a, [item]) == {item: 120}
    assert await _minutes(world, a, [item], billable_only=True) == {item: 50}


async def test_another_tenants_worklogs_are_never_counted(world: World) -> None:
    a, b = world.a, world.b
    theirs = await _item(world, b)
    await _log(world, b, theirs, 600)
    assert await _minutes(world, a, [theirs]) == {theirs: 0}  # RLS, as the app role
    assert await _minutes(world, b, [theirs]) == {theirs: 600}


async def test_chunks_answer_every_id_once(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(minutes_service, "CHUNK", 2)
    a = world.a
    items = [await _item(world, a) for _ in range(5)]
    for n, item in enumerate(items, start=1):
        await _log(world, a, item, n * 10)
    found = await _minutes(world, a, [*items, items[0]])
    assert found == {item: n * 10 for n, item in enumerate(items, start=1)}


async def test_naive_empty_or_inverted_windows_and_too_many_ids_are_refused(
    world: World,
) -> None:
    a = world.a
    cases: list[tuple[dict[str, Any], str]] = [
        ({"since": datetime(2026, 1, 1)}, "naive_window"),  # noqa: DTZ001 - the naive case
        ({"until": SINCE}, "empty_window"),
        ({"since": UNTIL, "until": SINCE}, "empty_window"),
    ]
    for window, reason in cases:
        with pytest.raises(MinutesRefused) as refused:
            await _minutes(world, a, [uuid.uuid4()], **window)
        assert refused.value.reason == reason
    too_many = [uuid.uuid4() for _ in range(minutes_service.MAX_ITEMS + 1)]
    with pytest.raises(MinutesRefused) as bounded:
        await _minutes(world, a, too_many)
    assert bounded.value.reason == "too_many_items"


@pytest.mark.timing
async def test_one_call_stays_fast_without_planner_statistics(world: World) -> None:
    """12,000 work items with two worklogs each, queried before any ANALYZE (#1053)."""
    a = world.a
    sample = await world.create(a, a.admin)
    volume = 12_000
    stamp = uuid.uuid4().hex[:6]
    columns = [
        r["column_name"]
        for r in await world.sql(
            "SELECT column_name FROM information_schema.columns"
            " WHERE table_name = 'work_items' AND table_schema = 'public'"
            " AND is_generated = 'NEVER'"
            " AND column_name NOT IN ('id', 'display_id', 'display_number')"
        )
    ]
    listed = ", ".join(columns)
    base = random.randrange(10**9, 2 * 10**9)  # noqa: S311 - free display numbers, not security
    # Copies of a real incident (every NOT NULL column as the API filled it), two worklogs each,
    # in one statement. Column names come from the catalogue and every value is bound.
    ids = [
        r["id"]
        for r in await world.sql(
            "WITH made AS MATERIALIZED (SELECT gen_random_uuid() AS id, g"  # noqa: S608
            " FROM generate_series(1, $4) g),"
            f" copied AS (INSERT INTO work_items (id, display_id, display_number, {listed})"
            f" SELECT m.id, 'WLM-{stamp}-' || m.g, $3 + m.g, {listed}"
            " FROM made m, work_items s WHERE s.id = $1),"
            " logged AS (INSERT INTO work_item_worklogs (id, tenant_id, work_item_id, owner_id,"
            " worklog_type, started_at, ended_at, minutes)"
            " SELECT gen_random_uuid(), $2, m.id, $5, 'fix',"
            " $6::timestamptz + (n || ' hours')::interval,"
            " $6::timestamptz + (n || ' hours')::interval + interval '30 minutes', 30"
            " FROM made m, generate_series(0, 1) n)"
            " SELECT id FROM made",
            uuid.UUID(sample["id"]),
            a.tenant,
            base,
            volume,
            a.admin,
            INSIDE,
        )
    ]
    await _minutes(world, a, ids)  # warm the connection, not the statistics
    started = time.perf_counter()
    found = await _minutes(world, a, ids)
    took = time.perf_counter() - started
    assert sum(found.values()) == volume * 60
    timing.record("work_items_worklog_minutes_12k", {"seconds": round(took, 3)})
    assert took < timing.limit(MINUTES_SECONDS), f"the minutes took {took:.2f}s"


async def _visible(world: World, org: Org, user: uuid.UUID, ids: list[uuid.UUID]) -> Any:  # noqa: ANN401 - the port's answer
    async with world.app.state.db.tenant_session(TenantContext(org.tenant, user_id=user)) as s:
        subject = await subject_for(s, org.tenant, user)
        return await visible_incidents(s, subject, ids)


async def test_visible_incidents_names_only_what_the_person_may_see(world: World) -> None:
    """The contract line's link check (B6): the incidents list's own rule, named."""
    a, b = world.a, world.b
    mine, gone = await _item(world, a), await _item(world, a)
    await world.sql("UPDATE work_items SET deleted_at = now() WHERE id = $1", gone)
    theirs = await _item(world, b)
    found = await _visible(world, a, a.admin, [mine, gone, theirs, mine])
    assert set(found) == {mine}
    display_id, subject = found[mine]
    assert display_id.startswith("INC-")
    assert subject
    assert await _visible(world, a, a.requester, [mine]) == {}  # no incidents.view: nothing


async def test_visible_incidents_takes_a_bounded_list(world: World) -> None:
    a = world.a
    too_many = [uuid.uuid4() for _ in range(visible_service.MAX_IDS + 1)]
    with pytest.raises(visible_service.TooManyIds):
        await _visible(world, a, a.admin, too_many)
    assert await _visible(world, a, a.admin, []) == {}


async def test_visible_incidents_leaves_out_what_a_technicians_scope_does_not_reach(
    world: World,
) -> None:
    """Lane C's #1057 review: the technician's group scope (D-052), as the detail route's."""
    a = world.a
    theirs = await world.create(a, a.admin, group_id=str(a.gb), requester_id=str(a.requester2))
    ours = await world.create(a, a.admin, group_id=str(a.ga), requester_id=str(a.requester2))
    ids = [uuid.UUID(theirs["id"]), uuid.UUID(ours["id"])]
    assert set(await _visible(world, a, a.admin, ids)) == set(ids)
    assert set(await _visible(world, a, a.tech_a, ids)) == {uuid.UUID(ours["id"])}  # GA only
    assert (await world.get(a, a.tech_a, theirs)).status_code == 404  # the detail route agrees


async def test_visible_incidents_withholds_a_subject_field_access_hides(world: World) -> None:
    """Lane C's #1057 review: a hidden or masked subject is None, the display ID still given.

    The field-access catalogue does not offer `subject` to role rules today (test_field_access_api),
    so the person's compiled rules are set directly: the port must hold if that ever changes.
    """
    a = world.a
    item = await _item(world, a)
    async with world.app.state.db.tenant_session(TenantContext(a.tenant, user_id=a.admin)) as s:
        admin = await subject_for(s, a.tenant, a.admin)
        for mode in ("hidden", "masked"):
            limited = replace(admin, field_access={"incident": {"subject": mode}})
            [(display_id, subject)] = (await visible_incidents(s, limited, [item])).values()
            assert display_id.startswith("INC-")
            assert subject is None
