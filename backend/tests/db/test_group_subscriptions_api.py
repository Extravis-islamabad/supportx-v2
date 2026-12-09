"""A support group's own notification subscriptions (WP-056 S2c; REQ-NTF-026).

AC1: turning on "new record in the group" for group A notifies A's members when a record arrives,
with no other setting (the event's shipped rule stays off). AC2: a tenant rule saved as off stops
it, and the group's page says so. Lane B's notes: the head audience is the group's lead; a removed
group stops notifying; "updated in group" counts only saves with history, and a burst of edits
within ten minutes sends one message per person. RLS on the table; saves use If-Match.
"""

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import text

from app.core.tenancy import TenantContext
from app.modules.notifications.service import group_subscriptions
from app.shared.events import Actor, EventEnvelope
from app.shared.notifications.ports import RecordContext
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import Org, World, problem
from tests.db.test_notifications_api import deliveries, run_engine

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixtures, re-used

CREATED = "incident.created_in_group"
UPDATED = "incident.updated_in_group"


def _path(group: uuid.UUID) -> str:
    return f"/notifications/groups/{group}/subscriptions"


async def _subscribe(world: World, org: Org, group: uuid.UUID, events: dict[str, Any]) -> Any:  # noqa: ANN401 - JSON
    current = await world.call("GET", _path(group), org, org.admin)
    assert current.status_code == 200, current.text
    return await world.call(
        "PUT",
        _path(group),
        org,
        org.admin,
        json={"events": events},
        headers={"If-Match": current.headers["ETag"]},
    )


async def _members(world: World, org: Org, group: uuid.UUID) -> set[uuid.UUID]:
    rows = await world.sql(
        "SELECT user_id FROM group_members WHERE tenant_id = $1 AND group_id = $2",
        org.tenant,
        group,
    )
    return {r["user_id"] for r in rows}


def _told(rows: list[Any], code: str, channel: str = "in_app") -> list[Any]:
    return [r for r in rows if r["event_code"] == code and r["channel"] == channel]


async def test_ac1_a_group_subscription_notifies_its_members_with_no_other_setting(
    world: World,
) -> None:
    a = world.a
    shown = await world.call("GET", _path(a.ga), a, a.admin)
    assert shown.status_code == 200, shown.text
    codes = {e["event_code"] for e in shown.json()["events"]}
    assert {CREATED, UPDATED} <= codes
    assert all(e["audience"] is None for e in shown.json()["events"])  # off until chosen
    saved = await _subscribe(world, a, a.ga, {CREATED: "members"})
    assert saved.status_code == 200, saved.text
    assert saved.json()["version"] == 1
    item = await world.create(a, a.lead, subject="QA-1209 group sub", group_id=str(a.ga))
    await run_engine(world, a)
    told = _told(list(await deliveries(world, a, item)), CREATED)
    expected = await _members(world, a, a.ga) - {a.lead}  # never the person who did it
    assert {r["user_id"] for r in told} == expected
    assert all(list(r["reasons"]) == ["group_subscription"] for r in told)


async def test_a_subscriber_who_cannot_see_the_record_is_told_nothing(world: World) -> None:
    """Condition 1 (coordinator, #843): the per-recipient access check covers subscribers too."""
    a = world.a
    await world.sql(
        "INSERT INTO group_members (tenant_id, group_id, user_id) VALUES ($1, $2, $3)"
        " ON CONFLICT DO NOTHING",
        a.tenant,
        a.gb,
        a.requester2,
    )
    saved = await _subscribe(world, a, a.gb, {CREATED: "members"})
    assert saved.status_code == 200, saved.text
    item = await world.create(
        a, a.admin, subject="QA-1209 hidden from a member", group_id=str(a.gb)
    )
    await run_engine(world, a)
    rows = _told(list(await deliveries(world, a, item)), CREATED)
    theirs = [r for r in rows if r["user_id"] == a.requester2]
    assert theirs, "the requester is a member, so the subscription reached them"
    assert {(r["state"], r["reason"]) for r in theirs} == {("suppressed", "no_access")}
    await world.sql(
        "DELETE FROM group_members WHERE tenant_id = $1 AND group_id = $2 AND user_id = $3",
        a.tenant,
        a.gb,
        a.requester2,
    )


async def test_the_head_audience_is_the_groups_lead_only(world: World) -> None:
    a = world.a
    await world.sql("UPDATE support_groups SET lead_id = $1 WHERE id = $2", a.tech_a, a.gb)
    saved = await _subscribe(world, a, a.gb, {CREATED: "head"})
    assert saved.status_code == 200, saved.text
    item = await world.create(a, a.admin, subject="QA-1209 head only", group_id=str(a.gb))
    await run_engine(world, a)
    told = _told(list(await deliveries(world, a, item)), CREATED)
    assert [r["user_id"] for r in told] == [a.tech_a]


async def test_updates_with_history_notify_once_per_burst(world: World) -> None:
    a = world.a
    saved = await _subscribe(world, a, a.ga, {CREATED: None, UPDATED: "members"})
    assert saved.status_code == 200, saved.text
    item = await world.create(a, a.lead, subject="QA-1209 burst", group_id=str(a.ga))
    first = await world.patch(a, a.lead, item, subject="QA-1209 burst, edited")
    assert first.status_code == 200, first.text
    second = await world.patch(a, a.lead, first.json(), subject="QA-1209 burst, edited again")
    assert second.status_code == 200, second.text
    await run_engine(world, a)
    told = _told(list(await deliveries(world, a, item)), UPDATED)
    people = await _members(world, a, a.ga) - {a.lead}
    sent = [r for r in told if r["state"] != "suppressed"]
    coalesced = [r for r in told if r["reason"] == "coalesced"]
    assert {r["user_id"] for r in sent} == people
    assert len(sent) == len(people)  # one each for the two edits
    assert {r["user_id"] for r in coalesced} == people


async def test_a_removed_group_stops_notifying_and_its_subscriptions_clear(world: World) -> None:
    """The group-removed event clears its row; until then the engine skips the removed group."""
    a = world.a
    saved = await _subscribe(world, a, a.ga, {CREATED: "members", UPDATED: None})
    assert saved.status_code == 200, saved.text
    envelope = EventEnvelope(
        event_id=uuid.uuid4(),
        event_type="organization.support_group.changed",
        schema_version=1,
        tenant_id=a.tenant,
        actor=Actor.system("organization"),
        occurred_at=datetime.now(UTC),
        aggregate_type="support_group",
        aggregate_id=str(a.ga),
        payload={"group_id": str(a.ga), "changed_fields": ["deleted_at"]},
    )
    # One session, rolled back: the group stays for the other tests in this module.
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        await session.execute(
            text("UPDATE support_groups SET deleted_at = now() WHERE id = :g"), {"g": a.ga}
        )
        context = RecordContext(
            record_id=uuid.uuid4(),
            display_id="INC-0",
            link="/x",
            variables={},
            public_variables={},
            relatives={},
            conditions={},
            group_id=a.ga,
        )
        assert await group_subscriptions.subscribers(session, context, CREATED) == []
        await group_subscriptions.on_group_changed(envelope, session)
        live = await session.scalar(
            text(
                "SELECT count(*) FROM notification_group_subscriptions"
                " WHERE group_id = :g AND deleted_at IS NULL"
            ),
            {"g": a.ga},
        )
        assert live == 0
        await session.rollback()
    # Rolled back: the group and its subscriptions are as they were for the other tests.
    kept = await world.sql(
        "SELECT g.deleted_at AS gone, s.deleted_at AS cleared FROM support_groups g"
        " JOIN notification_group_subscriptions s ON s.group_id = g.id WHERE g.id = $1",
        a.ga,
    )
    assert [(r["gone"], r["cleared"]) for r in kept] == [(None, None)]


async def test_ac2_a_tenant_rule_turned_off_stops_every_groups_subscription(world: World) -> None:
    b = world.b
    saved = await _subscribe(world, b, b.ga, {CREATED: "members"})
    assert saved.status_code == 200, saved.text
    rules = await world.call("GET", "/notifications/rules", b, b.admin)
    rule = next(r for r in rules.json() if r["event_code"] == CREATED)
    keys = ("recipients", "channels", "user_ids", "group_ids", "conditions")
    off = await world.call(
        "PUT",
        f"/notifications/rules/{CREATED}",
        b,
        b.admin,
        json={**{k: rule[k] for k in keys}, "enabled": False},
        headers={"If-Match": f'"{rule["version"]}"'},
    )
    assert off.status_code == 200, off.text
    shown = (await world.call("GET", _path(b.ga), b, b.admin)).json()
    created = next(e for e in shown["events"] if e["event_code"] == CREATED)
    assert (created["audience"], created["turned_off"]) == ("members", True)
    item = await world.create(b, b.lead, subject="QA-1209 org off", group_id=str(b.ga))
    await run_engine(world, b)
    assert _told(list(await deliveries(world, b, item)), CREATED) == []


async def test_saves_name_their_version_and_refuse_what_is_not_offered(world: World) -> None:
    a = world.a
    first = await _subscribe(world, a, a.gb, {CREATED: None})
    assert first.status_code == 200, first.text  # a saved version, so "0" is stale
    stale = await world.call(
        "PUT", _path(a.gb), a, a.admin, json={"events": {}}, headers={"If-Match": '"0"'}
    )
    assert stale.status_code == 409, stale.text
    assert problem(stale) == (409, "version_conflict")
    unknown = await _subscribe(world, a, a.ga, {"incident.created": "members"})
    assert problem(unknown) == (422, "validation_failed")
    looked = await world.call("GET", _path(a.ga), a, a.tech_b)
    assert looked.status_code == 403


async def test_group_subscriptions_are_isolated_by_rls(world: World) -> None:
    a, b = world.a, world.b
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        seen = await session.scalar(
            text("SELECT count(*) FROM notification_group_subscriptions WHERE group_id = :g"),
            {"g": a.ga},
        )
        assert seen == 0
        changed = await session.execute(
            text(
                "UPDATE notification_group_subscriptions SET events = '{}'::jsonb"
                " WHERE group_id = :g"
            ),
            {"g": a.ga},
        )
        assert getattr(changed, "rowcount", 0) == 0
    other = await world.call("GET", _path(a.ga), b, b.admin)
    assert other.status_code == 404  # another tenant's group does not exist here
