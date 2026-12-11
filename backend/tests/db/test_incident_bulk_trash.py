"""QA P2-08 (coverage 3.8): an incident list's bulk "Move to trash". Real PostgreSQL.

The job needs incidents.delete to be asked for at all; each record checks again, so one the
person may not delete is skipped and named. Moved records are in the trash (404 until
restored), and a technician without the right is refused outright.
"""

import uuid
from typing import Any

import pytest

from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import CONSOLE, Org, World, problem

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixtures, used by name


async def _trash(world: World, org: Org, user: uuid.UUID, records: list[dict[str, Any]]) -> Any:  # noqa: ANN401 - response
    return await world.call(
        "POST",
        "/incidents/bulk",
        org,
        user,
        json={"action": "delete", "changes": {}, "record_ids": [r["id"] for r in records]},
        headers={"Idempotency-Key": str(uuid.uuid4()), **CONSOLE},
    )


async def test_qa_p2_08_incidents_move_to_the_trash_in_bulk(world: World) -> None:
    from app.modules.work_items.service.bulk import run_bulk_jobs  # noqa: PLC0415 - the runner

    a = world.a
    first = await world.create(a, a.admin, group_id=str(a.ga))
    second = await world.create(a, a.admin, group_id=str(a.ga))
    started = await _trash(world, a, a.admin, [first, second])
    assert started.status_code == 202, started.text
    await run_bulk_jobs(world.app.state.db, world.app.state.settings)
    done = await world.call("GET", f"/incidents/bulk-jobs/{started.json()['id']}", a, a.admin)
    assert done.json()["done_count"] == 2, done.text
    for item in (first, second):
        gone = await world.call("GET", f"/incidents/{item['id']}", a, a.admin)
        assert gone.status_code == 404, gone.text  # in the trash


async def test_qa_p2_08_a_mixed_selection_trashes_only_what_it_may(world: World) -> None:
    """The coordinator: the allowed ones go to the trash, each with its own audit entry and
    outbox event; the rest are skipped and reported by count and a labelled reason, never an
    internal ID (one of another tenant's records is not even found)."""
    from app.modules.work_items.service.bulk import run_bulk_jobs  # noqa: PLC0415 - the runner

    a, b = world.a, world.b
    mine = await world.create(a, a.admin, group_id=str(a.ga))
    theirs = await world.create(b, b.admin, group_id=str(b.ga))
    started = await _trash(world, a, a.admin, [mine, theirs])
    assert started.status_code == 202, started.text
    await run_bulk_jobs(world.app.state.db, world.app.state.settings)
    job = (
        await world.call("GET", f"/incidents/bulk-jobs/{started.json()['id']}", a, a.admin)
    ).json()
    assert (job["done_count"], job["skipped_count"]) == (1, 1), job
    skipped = [r for r in job["results"] if r["outcome"] == "skipped"]
    assert len(skipped) == 1
    assert skipped[0]["code"] is not None  # a reason the UI words (errors.<code>)
    assert skipped[0]["display_id"] is None  # nothing of the other tenant's record is shown
    still = await world.call("GET", f"/incidents/{theirs['id']}", b, b.admin)
    assert still.status_code == 200, still.text  # untouched
    audited = await world.sql(
        "SELECT count(*) AS n FROM audit_entries WHERE tenant_id = $1 AND object_id = $2"
        " AND action = 'incident.deleted'",
        a.tenant,
        mine["id"],
    )
    assert audited[0]["n"] == 1
    events = await world.sql(
        "SELECT count(*) AS n FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'work_items.work_item.deleted' AND aggregate_id::text = $2",
        a.tenant,
        mine["id"],
    )
    assert events[0]["n"] == 1


async def test_qa_p2_08_without_the_delete_right_it_is_refused(world: World) -> None:
    a = world.a
    item = await world.create(a, a.admin, group_id=str(a.ga))
    refused = await _trash(world, a, a.tech_a, [item])
    assert problem(refused)[0] == 403
