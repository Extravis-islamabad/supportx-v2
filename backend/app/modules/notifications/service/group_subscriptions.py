"""A support group's own notification subscriptions (WP-056 S2c; REQ-NTF-026).

A group subscribes its members, or only its head, to its group events ("new record in the
group", "record in the group updated"). They work on their own, with no separate global switch
(AC1): the engine adds the group's people even while the event's shipped rule is off. Only a
tenant rule saved as off stops them, and the group page says so, naming that rule (AC2).

The group's head is its lead, read through organization's public interface (rule e, lane B). A
removed group is skipped when its people are resolved, and organization's change event for a
removed group clears its row (lane B): a removed group's members stop getting its mail.
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, FieldError, NotFound, ValidationFailed
from app.modules.identity_access import Subject
from app.modules.notifications.domain.rules import Recipient
from app.modules.notifications.events import GroupSubscriptionsChanged
from app.modules.notifications.infra.models import NotificationGroupSubscription, NotificationRule
from app.modules.organization import existing_unit_ids, unit_heads, users_in_groups
from app.shared.events import ConsumerSpec, EventEnvelope, record_event
from app.shared.notifications.ports import NotificationEvent, RecordContext, record_sources
from app.shared.tenants import Keep

MEMBERS, HEAD = "members", "head"
AUDIENCES = frozenset({MEMBERS, HEAD})
GROUP_EVENT_SUFFIX = "_in_group"
REASON = "group_subscription"  # how the delivery log names this path to a person


@dataclass(frozen=True)
class GroupEventView:
    """One group event: what the group chose, and whether the organisation turned it off."""

    event: NotificationEvent
    record_type: str
    audience: str | None  # None: off for this group
    turned_off: bool  # a tenant rule saved as off stops it for every group (AC2)


@dataclass(frozen=True)
class GroupSubscriptionsView:
    """A group's subscriptions, every group event listed."""

    group_id: uuid.UUID
    version: int  # 0: never saved
    events: tuple[GroupEventView, ...]


def group_events() -> list[tuple[str, NotificationEvent]]:
    """Every event a group may subscribe to, with its record type, in the rules screen's order."""
    return [
        (source.record_type, event)
        for source in record_sources()
        for event in source.events
        if event.code.endswith(GROUP_EVENT_SUFFIX)
    ]


async def _row(session: AsyncSession, group_id: uuid.UUID) -> NotificationGroupSubscription | None:
    found: NotificationGroupSubscription | None = await session.scalar(
        select(NotificationGroupSubscription).where(
            NotificationGroupSubscription.group_id == group_id,
            NotificationGroupSubscription.deleted_at.is_(None),
        )
    )
    return found


async def _turned_off(session: AsyncSession, codes: Sequence[str]) -> frozenset[str]:
    """The events a tenant rule turned off (saved as off: not the shipped default)."""
    rows = await session.scalars(
        select(NotificationRule.event_code).where(
            NotificationRule.event_code.in_(list(codes)),
            NotificationRule.enabled.is_(False),
            NotificationRule.deleted_at.is_(None),
        )
    )
    return frozenset(rows)


async def _live_group(session: AsyncSession, group_id: uuid.UUID) -> None:
    if group_id not in await existing_unit_ids(session, "group", [group_id]):
        raise NotFound(code="notification_group_not_found")


async def view(session: AsyncSession, group_id: uuid.UUID) -> GroupSubscriptionsView:
    """The group's subscriptions, for its section on the group's page."""
    await _live_group(session, group_id)
    row = await _row(session, group_id)
    chosen: Mapping[str, str] = row.events if row is not None else {}
    events = group_events()
    off = await _turned_off(session, [event.code for _, event in events])
    return GroupSubscriptionsView(
        group_id=group_id,
        version=row.version if row is not None else 0,
        events=tuple(
            GroupEventView(event, record_type, chosen.get(event.code), event.code in off)
            for record_type, event in events
        ),
    )


def _field(code: str, problem: str) -> FieldError:
    return FieldError(
        field=f"body.events.{code}", code=problem, message_key=f"errors.field.{problem}"
    )


def _problems(wanted: Mapping[str, str | None]) -> list[FieldError]:
    known = {event.code for _, event in group_events()}
    errors: list[FieldError] = []
    for code, audience in wanted.items():
        if code not in known:
            errors.append(_field(code, "notification_group_event_unknown"))
        elif audience is not None and audience not in AUDIENCES:
            errors.append(_field(code, "notification_group_audience_unknown"))
    return errors


async def save(
    session: AsyncSession,
    subject: Subject,
    group_id: uuid.UUID,
    wanted: Mapping[str, str | None],
    *,
    expected_version: int,
) -> GroupSubscriptionsView:
    """The group's choices (an audience, or None for off), from the version read (rule g)."""
    await _live_group(session, group_id)
    if errors := _problems(wanted):
        raise ValidationFailed(errors=errors)
    row = await _row(session, group_id)
    current = row.version if row is not None else 0
    if expected_version != current:
        raise Conflict(code="version_conflict", params={"current": current})
    events = {code: audience for code, audience in wanted.items() if audience is not None}
    if row is None:
        row = NotificationGroupSubscription(
            tenant_id=subject.tenant_id,
            group_id=group_id,
            events=events,
            created_by=subject.user_id,
            updated_by=subject.user_id,
        )
        session.add(row)
    else:
        row.events = events
        row.updated_by = subject.user_id
        row.version += 1
    await session.flush()
    await record_event(
        session,
        GroupSubscriptionsChanged(group_id=group_id),
        aggregate_id=group_id,
        aggregate_version=row.version,
    )
    return await view(session, group_id)


async def subscribers(session: AsyncSession, context: RecordContext, code: str) -> list[Recipient]:
    """The people a record's group subscribed to this event (none when it did not, AC1).

    The caller leaves them out when a tenant rule turned the event off (AC2).
    """
    group = context.group_id
    if group is None or not code.endswith(GROUP_EVENT_SUFFIX):
        return []
    row = await _row(session, group)
    audience = row.events.get(code) if row is not None else None
    if audience is None or group not in await existing_unit_ids(session, "group", [group]):
        return []  # not subscribed, or the group was removed since (lane B)
    if audience == HEAD:
        lead, _ = await unit_heads(session, group, None)
        people: list[uuid.UUID] = [lead] if lead is not None else []
    else:
        people = list(await session.scalars(users_in_groups(frozenset({group}))))
    return [Recipient(person, (REASON,)) for person in sorted(set(people))]


async def turned_off(session: AsyncSession, code: str) -> bool:
    """Whether a tenant rule turned this event off (it then stops group subscriptions, AC2)."""
    return code in await _turned_off(session, [code])


async def on_group_changed(envelope: EventEnvelope, session: AsyncSession | None) -> None:
    """Consumer: a removed group's subscriptions are cleared, so its people stop getting mail."""
    assert session is not None  # noqa: S101 - transactional consumer
    group = uuid.UUID(str(envelope.payload["group_id"]))
    if group in await existing_unit_ids(session, "group", [group]):
        return  # still there: a rename or a member change keeps its subscriptions
    row = await _row(session, group)
    if row is not None:
        row.deleted_at = envelope.occurred_at
        row.version += 1


GROUP_REMOVED = ConsumerSpec(
    name="notifications__group_subscriptions_removed",
    event_types=("organization.support_group.changed",),
    handler=on_group_changed,
    when_read_only=Keep("D-201: a removed group stops notifying, read-only or not"),
)
