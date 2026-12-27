"""The portal's live channel admits exactly whom the portal's read rule admits (QA 12-13 R4-1).

Real PostgreSQL with RLS. An approver could open the request they were asked about (QA10-P2-06)
but was refused its `portal_wi` channel, so their page said "live updates paused" for ever. The
channel now asks the same rule as the GET (one policy layer, §11.2): the requester, the person it
is for and a named approver join; a replaced approver (REQ-SR-042), an unrelated requester and
another tenant do not, and the GET says the same. What the channel carries stays portal-safe for
an approver: IDs, the portal fields that changed and the version, never a private note.
"""

import uuid

from app.core.database import Database
from app.core.tenancy import TenantContext
from app.modules.identity_access import subject_for
from app.modules.work_items.service.realtime import CHANNELS, PORTAL_KIND, ROUTES
from app.shared.events import EventEnvelope
from app.shared.realtime import Channel, ChannelRequest, Publication
from conftest import assign_system_role
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_approvals_api import approvals, manager_of, waiting
from tests.db.test_conversation_api import events_of
from tests.db.test_incidents_api import CONSOLE, Org, World, role
from tests.db.test_request_modify_approvers_api import _act, _manager
from tests.db.test_users_api import seed_users

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world"]  # the fixtures, re-used

PORTAL = "/portal/service-requests"
PORTAL_INC = "/portal/incidents"


async def _joins(world: World, org: Org, user: uuid.UUID, record_id: str) -> bool:
    spec = next(c for c in CHANNELS if c.kind == PORTAL_KIND)
    async with world.app.state.db.tenant_session(TenantContext(org.tenant, user_id=user)) as s:
        subject = await subject_for(s, org.tenant, user)
        request = ChannelRequest(
            Channel(org.tenant, PORTAL_KIND, record_id), org.tenant, user, subject, s
        )
        return await spec.authorize(request) is not None


async def _reads(
    world: World, org: Org, user: uuid.UUID, record_id: str, path: str = PORTAL
) -> bool:
    got = await world.call("GET", f"{path}/{record_id}", org, user)
    assert got.status_code in {200, 404}, got.text
    return got.status_code == 200


async def test_r4_1_the_channel_admits_whom_the_read_rule_admits(world: World) -> None:
    a, b = world.a, world.b
    await manager_of(world, a.requester, a.requester2)  # a requester-only manager approves
    record = await waiting(world, a)
    [stranger] = await seed_users(world.db, a.tenant, [{"user_type": "requester"}])
    await assign_system_role(world.db.admin_url, a.tenant, stranger, "requester")

    for org, user, admitted in (
        (a, a.requester, True),  # the requester
        (a, a.requester2, True),  # the named approver (was 403 on the channel)
        (a, stranger, False),  # a requester with no reach and no approval
        (b, b.requester, False),  # another tenant: RLS hides the row
    ):
        assert await _reads(world, org, user, record["id"]) is admitted, user
        assert await _joins(world, org, user, record["id"]) is admitted, user
    assert not await _joins(world, a, a.requester, "not-a-uuid")


async def test_r4_1_a_replaced_approver_neither_reads_nor_hears(world: World) -> None:
    a = world.a
    await manager_of(world, a.requester, a.requester2)
    record = await waiting(world, a)
    assert await _joins(world, a, a.requester2, record["id"])
    sdm = await _manager(world, a)
    [mine] = [
        e
        for e in await approvals(world, a, a.admin, record)
        if e["approver_id"] == str(a.requester2)
    ]
    swapped = await _act(world, a, sdm, record, f"{mine['id']}/replace", approver_id=str(a.tech_b))
    assert swapped.status_code == 200, swapped.text
    assert not await _reads(world, a, a.requester2, record["id"])  # off the approval: 404
    assert not await _joins(world, a, a.requester2, record["id"])


async def test_r4_1_what_an_approver_hears_is_portal_safe(world: World) -> None:
    """IDs, the changed portal fields and the version; a private note says nothing there."""
    a = world.a
    await manager_of(world, a.requester, a.requester2)
    record = await waiting(world, a)
    channel = f"t:{a.tenant}:portal_wi:{record['id']}"
    for kind, visibility, words in (
        ("note", "private", "<p>Budget is tight this quarter</p>"),
        ("reply", "public", "<p>Which colour would you like?</p>"),
    ):
        made = await world.call(
            "POST",
            f"/service-requests/{record['id']}/conversation",
            a,
            a.admin,
            json={"kind": kind, "visibility": visibility, "body": words},
            headers=CONSOLE,
        )
        assert made.status_code == 201, made.text
    db: Database = world.app.state.db
    heard = []
    for event in await events_of(world, "work_item_conversation"):
        if event.payload.get("work_item_id") != record["id"]:
            continue
        published = await _published(db, a, event)
        if channel in published:
            heard.append(published[channel])
    assert len(heard) == 1  # the public reply only
    [said] = heard
    assert said.ids
    assert all(_is_uuid(i) for i in said.ids)
    assert "Budget" not in repr(said)
    assert "colour" not in repr(said)


def _is_uuid(text: str) -> bool:
    try:
        uuid.UUID(text)
    except ValueError:
        return False
    return True


async def _published(db: Database, org: Org, envelope: EventEnvelope) -> dict[str, Publication]:
    async with db.tenant_session(TenantContext(org.tenant)) as session:
        for spec in ROUTES:
            if envelope.event_type in spec.event_types:
                effects = await spec.route(envelope, session)
                return {p.channel.name: p for p in effects.publications}
    return {}


async def _grant(world: World, org: Org, user: uuid.UUID, permission: str, scope: str) -> None:
    granted = await role(
        world, org, f"R4-1 {permission} {uuid.uuid4().hex[:6]}", [(permission, scope)]
    )
    assigned = await world.call("PUT", f"/users/{user}/roles/{granted}", org, org.admin)
    assert assigned.status_code in {200, 204}, assigned.text


async def test_r4_1_requester_side_viewers_who_read_also_hear(world: World) -> None:
    """The coordinator's option a: reports, department and site viewers who can GET the record
    join its portal channel; without that reach they do neither. Staff stay off it (D4)."""
    a = world.a
    boss, report, dept_viewer, site_viewer = await seed_users(
        world.db, a.tenant, [{"user_type": "requester"} for _ in range(4)]
    )
    for person in (boss, report, dept_viewer, site_viewer):  # the portal's own baseline role
        await assign_system_role(world.db.admin_url, a.tenant, person, "requester")
    dept, site = uuid.uuid4(), uuid.uuid4()
    await world.sql(
        "INSERT INTO departments (id, tenant_id, name) VALUES ($1, $2, $3)",
        dept,
        a.tenant,
        "R4-1 dept",
    )
    await world.sql(
        "INSERT INTO sites (id, tenant_id, name) VALUES ($1, $2, $3)", site, a.tenant, "R4-1 site"
    )
    await world.sql("UPDATE users SET manager_id = $1 WHERE id = $2", boss, report)
    await world.sql("UPDATE users SET department_id = $1 WHERE id = $2", dept, dept_viewer)
    await world.sql("UPDATE users SET site_id = $1 WHERE id = $2", site, site_viewer)
    item = await world.create(
        a, a.admin, requester_id=str(report), department_id=str(dept), site_id=str(site)
    )
    for viewer, permission, scope in (
        (boss, "work_items.view_reports", "all"),
        (dept_viewer, "work_items.view_department", "all"),
        (site_viewer, "requests.view", "site"),
    ):
        assert not await _reads(world, a, viewer, item["id"], PORTAL_INC), permission
        assert not await _joins(world, a, viewer, item["id"]), permission
        await _grant(world, a, viewer, permission, scope)
        assert await _reads(world, a, viewer, item["id"], PORTAL_INC), permission
        assert await _joins(world, a, viewer, item["id"]), permission
    # Staff read every record through reach `all` but follow the record channel instead (D4).
    assert await _reads(world, a, a.tech_a, item["id"], PORTAL_INC)
    assert not await _joins(world, a, a.tech_a, item["id"])
