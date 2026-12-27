"""A window that runs out tells the followers (WP-062b; REQ-PRT-009 AC3). Real PostgreSQL.

The sweep records one `window_ended` per (announcement, publish_until), per tenant, through the
outbox only, under the app role (no SELECT on the outbox): a re-run writes nothing, an edited
window ends again, a window still open or past the look-back is left alone, and another tenant's
run never touches it. The followers are told through the one notification engine.
"""

import uuid
from datetime import UTC, datetime, timedelta

import asyncpg

from app.core.database import Database, create_engine
from app.core.tenancy import TenantContext
from app.modules.announcements.events import AnnouncementWindowEnded
from app.modules.announcements.service import expiry
from app.shared.events import record_event, stable_event_id
from tests.db.test_announcement_personal_api import _deliveries
from tests.db.test_announcements_api import BASE, World, world

__all__ = ["world"]  # the fixture, re-used

BACK = timedelta(hours=24)


async def _ended(world: World, tenant: uuid.UUID, now: datetime | None = None) -> int:
    """One run of the sweep for a tenant, as the worker makes it (the app role)."""
    database = Database(create_engine(world.db.app_url, application_name="tests"))
    try:
        async with database.tenant_session(TenantContext(tenant)) as session:
            return await expiry.ended_windows(session, now or datetime.now(UTC), BACK)
    finally:
        await database.dispose()


async def _window_ended_rows(world: World, announcement_id: str) -> int:
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        return int(
            await conn.fetchval(
                "SELECT count(*) FROM outbox_events WHERE aggregate_id = $1 AND event_type = $2",
                announcement_id,
                AnnouncementWindowEnded.event_type,
            )
        )
    finally:
        await conn.close()


async def _window(world: World, announcement_id: str, until: datetime) -> None:
    await world.sql(
        "UPDATE announcements SET publish_from = NULL, publish_until = $2 WHERE id = $1",
        uuid.UUID(announcement_id),
        until,
    )


async def test_a_window_that_ran_out_is_told_once_and_again_after_an_edit(world: World) -> None:
    a = world.a
    live = await world.published(a, title="Network work tonight")
    await world.call("PUT", f"{BASE}/{live['id']}/follow", a, a.requester)
    await _window(world, live["id"], datetime.now(UTC) - timedelta(minutes=1))
    assert await _ended(world, a.tenant) == 1
    assert await _ended(world, a.tenant) == 0  # the same window again: nothing new
    assert await _window_ended_rows(world, live["id"]) == 1
    told = await _deliveries(world, a.tenant, live["id"])
    assert ("announcement.ended", a.requester) in told
    # The window was edited and ran out again: a new window, told again (the coordinator's key).
    await _window(world, live["id"], datetime.now(UTC) - timedelta(seconds=10))
    assert await _ended(world, a.tenant) == 1
    assert await _window_ended_rows(world, live["id"]) == 2


async def test_open_windows_old_windows_and_other_tenants_are_left_alone(world: World) -> None:
    a, b = world.a, world.b
    still_open = await world.published(a, title="Still on")
    long_ago = await world.published(a, title="Ended yesterday and more")
    ending = await world.published(a, title="Ends now")
    now = datetime.now(UTC)
    await _window(world, still_open["id"], now + timedelta(hours=1))
    await _window(world, long_ago["id"], now - BACK - timedelta(minutes=5))
    await _window(world, ending["id"], now - timedelta(minutes=1))
    assert await _ended(world, b.tenant, now) == 0  # B's run never sees A's (RLS)
    assert await _window_ended_rows(world, ending["id"]) == 0
    assert await _ended(world, a.tenant, now) == 1
    assert await _window_ended_rows(world, still_open["id"]) == 0
    assert await _window_ended_rows(world, long_ago["id"]) == 0  # past the look-back


async def test_a_stable_event_id_is_written_once_under_the_app_role(world: World) -> None:
    """Lane B's condition 4: the second call inserts nothing, says so, and one row is kept."""
    a = world.a
    live = await world.published(a, title="Once only")
    until = datetime.now(UTC) - timedelta(minutes=2)
    event_id = stable_event_id(a.tenant, f"test:{live['id']}", until)
    database = Database(create_engine(world.db.app_url, application_name="tests"))
    try:
        for expected in (True, False):
            async with database.tenant_session(TenantContext(a.tenant)) as session:
                written = await record_event(
                    session,
                    AnnouncementWindowEnded(
                        announcement_id=uuid.UUID(live["id"]), publish_until=until
                    ),
                    aggregate_id=live["id"],
                    event_id=event_id,
                )
            assert (written is not None) is expected
    finally:
        await database.dispose()
    assert await _window_ended_rows(world, live["id"]) == 1
