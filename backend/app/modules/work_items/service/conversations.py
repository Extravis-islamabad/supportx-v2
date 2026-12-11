"""Conversation, followers, mentions, typing, counters and reply templates (WP-020b).

Each write, in one transaction with the work item's rules (service/work_items.py):

1. the record must be visible (404) and the action's permission must reach it (403): a private
   note needs `add_note` (followers with access have it, D-068); a reply, a public note or making
   a note public needs `reply`;
2. the body is sanitised with the one allow-list (REQ-INC-064) and checked;
3. the entry is saved; a reply waits (`waiting`, reason `mail_not_configured`) while no email
   channel exists, or is queued for sending (WP-024), so it is never silently lost;
4. the first response is stamped once, by the actions the tenant counts (REQ-INC-065);
5. mentioned people who may see the record follow it; the others are reported back to the author
   and not notified (REQ-INC-063);
6. history on the work item and the outbox event; notifications (WP-023) start from the event.
"""

import html
import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, tzinfo
from typing import Any, Protocol

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import SESSION_SETTINGS_KEY
from app.core.errors import NotFound, PermissionDenied
from app.modules.identity_access import Subject, authorize_stored, user_contacts
from app.modules.work_items.domain.conversation import (
    BODY_MAX,
    RECIPIENTS_MAX,
    EntryKind,
    FollowReason,
    ReplyMode,
    Visibility,
    delivery_for,
    mentioned_ids,
    reply_is_inbound,
    stamps_first_response,
    unmention,
)
from app.modules.work_items.domain.parts import LinkKind
from app.modules.work_items.domain.types import TYPES, WorkItemType, WorkItemTypeCode
from app.modules.work_items.events import (
    WorkItemConversationAdded,
    WorkItemConversationVisibilityChanged,
    WorkItemUpdated,
)
from app.modules.work_items.infra.models import (
    WorkItem,
    WorkItemConversation,
    WorkItemFollower,
    WorkItemLink,
)
from app.modules.work_items.service import followers
from app.modules.work_items.service import work_items as items
from app.modules.work_items.service.access import RESOURCE
from app.modules.work_items.service.catalogue import load as load_catalogue
from app.shared.db.repository import Repository
from app.shared.events import record_event
from app.shared.history import Change, Source, record_changes
from app.shared.mail import mail_configured
from app.shared.richtext import is_blank, sanitize_html

TIMELINE_MAX = 500
_EMAIL = re.compile(r"^[^@\s<>\"',;]+@[^@\s<>\"',;]+\.[^@\s<>\"',;]+$")


class Subjects(Protocol):
    """The part of the policy service a mention check needs (identity_access)."""

    async def subject(
        self, tenant_id: uuid.UUID, user_id: uuid.UUID, session: AsyncSession | None = ...
    ) -> Subject:
        """Another user's compiled subject."""
        ...


class ReplyPolicy(Subjects, items.PermissionHolders, Protocol):
    """The policy service as a reply needs it: mentions, and a requester's follow-up record."""


class ConversationRepository(Repository[WorkItemConversation]):
    """Conversation entries of the session's tenant."""

    model = WorkItemConversation


async def email_channel_configured(session: AsyncSession) -> bool:
    """Whether outgoing mail is set up (WP-024): a reply is then queued, else it waits.

    The notification engine moves the reply on from there (sent, retrying, failed), so the
    timeline never pretends a reply was sent (REQ-INC-059, REQ-INC-060).
    """
    # The running process's settings (the app's, a worker's); the global only for a bare script.
    found = session.info.get(SESSION_SETTINGS_KEY)
    return mail_configured(found if isinstance(found, Settings) else get_settings())


# --- reading --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Timeline:
    """A record's conversation as staff see it, oldest first, with who wrote what."""

    record: WorkItem
    entries: list[WorkItemConversation]
    truncated: bool
    names: dict[str, tuple[str, str]] = field(default_factory=dict)
    # WP-046b S2: entries of incidents merged into this one, by reference: record ID -> display ID
    # (only those the reader may view; each entry keeps its own visibility).
    merged_from: dict[uuid.UUID, str] = field(default_factory=dict)


async def merged_from(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, record: WorkItem
) -> dict[uuid.UUID, str]:
    """The records merged or converted into this one that the reader may view: ID -> display ID.

    A converted record is the other type: each is checked under its own type's permissions.
    """
    del wtype  # each source record is checked as its own type
    rows = await session.execute(
        select(WorkItem.id, WorkItem.display_id, WorkItem.type)
        .join(WorkItemLink, WorkItemLink.source_id == WorkItem.id)
        .where(
            WorkItemLink.target_id == record.id,
            WorkItemLink.kind.in_([LinkKind.MERGED_INTO.value, LinkKind.CONVERTED_TO.value]),
            WorkItemLink.deleted_at.is_(None),
        )
    )
    return {
        row_id: display
        for row_id, display, code in rows.all()
        if await items.may(session, subject, TYPES[WorkItemTypeCode(code)], "view", row_id)
    }


async def timeline(  # noqa: PLR0913 - the record and two optional filters, keyword-only
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    *,
    kind: EntryKind | None = None,
    visibility: Visibility | None = None,
) -> Timeline:
    """Replies and notes (public and private: staff see both), oldest first.

    At most TIMELINE_MAX entries (the newest ones; `truncated` says so). `visibility` narrows
    them on the server: a printout of public entries only never carries a private note (lane B,
    REQ-INC-126 AC1).
    """
    record = await items.visible_record(session, subject, wtype, record_id)
    sources = await merged_from(session, subject, wtype, record)
    query = select(WorkItemConversation).where(
        WorkItemConversation.work_item_id.in_([record.id, *sources]),
        WorkItemConversation.deleted_at.is_(None),
    )
    if kind is not None:
        query = query.where(WorkItemConversation.kind == kind)
    if visibility is not None:
        query = query.where(WorkItemConversation.visibility == visibility.value)
    rows = list(
        await session.scalars(
            query.order_by(
                WorkItemConversation.created_at.desc(), WorkItemConversation.id.desc()
            ).limit(TIMELINE_MAX + 1)
        )
    )
    truncated = len(rows) > TIMELINE_MAX
    entries = list(reversed(rows[:TIMELINE_MAX]))
    people = {str(e.created_by) for e in entries if e.created_by is not None}
    people |= {str(u) for e in entries for u in e.mentioned_ids}
    if record.created_by is not None:
        people.add(str(record.created_by))
    people.add(str(record.requester_id))
    names = await user_contacts(session, sorted(people))
    return Timeline(record, entries, truncated, names, sources)


# --- adding ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Added:
    """A saved entry, and the mentioned people who were not notified (they cannot see it)."""

    entry: WorkItemConversation
    not_notified: list[uuid.UUID]
    names: dict[str, tuple[str, str]]
    # A requester's late reply started a new record following this one (REQ-INC-098).
    follow_up: WorkItem | None = None


def _needed_action(kind: EntryKind, visibility: Visibility) -> str:
    return "add_note" if kind == EntryKind.NOTE and visibility == Visibility.PRIVATE else "reply"


def _addresses(values: Sequence[str]) -> tuple[list[str], list[str]]:
    """(valid, invalid): trimmed, lower-cased, de-duplicated in order."""
    cleaned: list[str] = []
    invalid: list[str] = []
    for raw in values:
        value = raw.strip().lower()
        if not value:
            continue
        if not _EMAIL.fullmatch(value) or len(value) > 254:  # noqa: PLR2004 - RFC 5321 limit
            invalid.append(raw.strip())
        elif value not in cleaned:
            cleaned.append(value)
    return cleaned, invalid


async def _default_to(session: AsyncSession, record: WorkItem) -> list[str]:
    """A plain reply goes to the requester (and the person it was raised for)."""
    people = [str(u) for u in (record.requester_id, record.on_behalf_of_id) if u is not None]
    contacts = await user_contacts(session, people)
    return [contacts[p][1].lower() for p in people if p in contacts and contacts[p][1]]


async def _check_recipients(  # noqa: PLR0913, PLR0917 - the composer's fields, explicit
    session: AsyncSession,
    record: WorkItem,
    kind: EntryKind,
    mode: ReplyMode | None,
    to: Sequence[str],
    cc: Sequence[str],
) -> tuple[dict[str, list[str]] | None, list[tuple[str, str]], dict[str, dict[str, str]]]:
    """(recipients, problems, problem params). Invalid addresses are named (QA C2)."""
    problems: list[tuple[str, str]] = []
    params: dict[str, dict[str, str]] = {}
    if kind == EntryKind.NOTE:
        if to or cc or mode is not None:
            problems.append(("to", "not_allowed_for_notes"))
        return None, problems, params
    to_list, to_bad = _addresses(to)
    cc_list, cc_bad = _addresses(cc)
    for name, bad in (("to", to_bad), ("cc", cc_bad)):
        if bad:
            problems.append((name, "invalid_email"))
            params[name] = {"addresses": ", ".join(bad)}
    if not to_list and mode != ReplyMode.FORWARD:
        to_list = await _default_to(session, record)
    # A wrong address already explains the empty To: no second "required" message (QA C2).
    if not to_list and not to_bad:
        problems.append(("to", "required"))
    if len(to_list) + len(cc_list) > RECIPIENTS_MAX:
        problems.append(("cc", "too_many"))
    return {"to": to_list, "cc": [c for c in cc_list if c not in to_list]}, problems, params


async def _may_see(  # noqa: PLR0913, PLR0917 - who asks, about whom, and where; explicit
    session: AsyncSession,
    policy: Subjects,
    subject: Subject,
    wtype: WorkItemType,
    user_id: uuid.UUID,
    record_id: uuid.UUID,
) -> bool:
    """Whether another person may see the record (mentions and added followers)."""
    other = await policy.subject(subject.tenant_id, user_id, session)
    permission = wtype.permission("view")
    if not other.holds(permission):
        return False
    return bool(
        await authorize_stored(session, other, permission, RESOURCE, WorkItem.id, record_id)
    )


def _staff_public(kind: str, visibility: str, *, by_requester: bool) -> bool:
    """A staff member's public reply or public note (REQ-SLA-006 AC2: restarts the cadence).

    Never the requester's own words, and never a private note; the same "staff" rule as the
    first response. Automated notes are private, so they never count.
    """
    public = kind == EntryKind.REPLY or visibility == Visibility.PUBLIC
    return public and not by_requester


async def _stamp_first_response(
    session: AsyncSession,
    record: WorkItem,
    source: Source,
    *,
    first: bool = True,
    update: bool = False,
) -> WorkItem:
    """Stamp the first response once (REQ-INC-065 AC3) and each public update (REQ-SLA-006).

    One versioned save, so the SLA clock sees both in the same run: the first response meets
    its target and the public update meets the cadence window and opens the next.
    """
    audience = items.audience_of(record)
    now = items.now()
    values: dict[str, Any] = {}
    if first:
        values["first_responded_at"] = now
    if update:
        values["last_public_update_at"] = now
    updated = await items.update_columns(session, record, record.version, values)
    await record_changes(
        session,
        record_type=followers.RECORD_TYPE,
        record_id=updated.id,
        version=updated.version,
        kind="updated",
        changes=[Change("first_responded_at", None, updated.first_responded_at.isoformat())]
        if first and updated.first_responded_at
        else [],
        source=source,
    )
    await record_event(
        session,
        WorkItemUpdated(
            work_item_id=updated.id,
            type=updated.type,
            display_id=updated.display_id,
            status=updated.status,
            status_category=updated.status_category,
            changed_fields=list(values),
            audience_before=audience,
        ),
        aggregate_id=updated.id,
        aggregate_version=updated.version,
    )
    return updated


def _entry_code(kind: str, visibility: str) -> str:
    """The history value of an entry: reply, public_note or private_note (labelled in the UI)."""
    return "reply" if kind == EntryKind.REPLY else f"{visibility}_note"


async def add_entry(  # noqa: PLR0913, C901, PLR0912 - the composer's fields and context, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    *,
    kind: EntryKind,
    visibility: Visibility | None,
    body: str,
    reply_mode: ReplyMode | None,
    to: Sequence[str],
    cc: Sequence[str],
    source: Source,
    policy: ReplyPolicy,
) -> Added:
    """Save a reply or a note (REQ-INC-057/058/061/063/065).

    A public reply by the requester (or the person it is for) moves the record on: resumed when
    it waits on them, reopened within the window, or followed by a new record (WP-020f).
    """
    if kind == EntryKind.REPLY:
        chosen = Visibility.PUBLIC if visibility is None else visibility
        mode: ReplyMode | None = reply_mode or ReplyMode.REPLY
    else:
        chosen = Visibility.PRIVATE if visibility is None else visibility  # D-079: private first
        mode = reply_mode
    record = await items.record_for_action(
        session, subject, wtype, _needed_action(kind, chosen), record_id
    )
    problems: list[tuple[str, str]] = []
    if kind == EntryKind.REPLY and chosen != Visibility.PUBLIC:
        problems.append(("visibility", "invalid_choice"))
    clean = sanitize_html(body)
    if is_blank(clean):
        problems.append(("body", "required"))
    elif len(clean) > BODY_MAX:
        problems.append(("body", "value_too_long"))
    recipients, recipient_problems, params = await _check_recipients(
        session, record, kind, mode, to, cc
    )
    problems += recipient_problems
    if problems:
        raise items.field_errors(problems, **params)
    # Mentions of people who are not users of this tenant become plain words (QA C3).
    claimed = mentioned_ids(clean)
    if claimed:
        known = await user_contacts(session, claimed)
        clean = unmention(clean, [u for u in claimed if u not in known])
    state, reason = delivery_for(
        kind,
        inbound=reply_is_inbound(
            subject.user_id, {record.requester_id, record.on_behalf_of_id}, source
        ),
        email_channel=await email_channel_configured(session),
    )
    mentioned: list[uuid.UUID] = []
    not_notified: list[uuid.UUID] = []
    for raw in mentioned_ids(clean):
        user_id = uuid.UUID(raw)
        if user_id == subject.user_id:
            continue
        if await _may_see(session, policy, subject, wtype, user_id, record.id):
            mentioned.append(user_id)
        else:
            not_notified.append(user_id)
    cat = await load_catalogue(session, wtype)
    first = stamps_first_response(
        kind,
        chosen,
        counted=cat.first_response_on,
        already_stamped=record.first_responded_at is not None,
        by_requester=subject.user_id in {record.requester_id, record.on_behalf_of_id},
    )
    entry = await ConversationRepository(session).add(
        WorkItemConversation(
            work_item_id=record.id,
            kind=kind,
            visibility=chosen,
            reply_mode=mode if kind == EntryKind.REPLY else None,
            body=clean,
            recipients=recipients,
            delivery_state=state,
            delivery_updated_at=None if state is None else datetime.now(UTC),
            delivery_reason=reason,
            first_response=first,
            mentioned_ids=mentioned,
        )
    )
    await record_changes(
        session,
        record_type=followers.RECORD_TYPE,
        record_id=record.id,
        version=record.version,
        kind="child_added",
        changes=[Change("conversation_entry", None, _entry_code(kind, chosen))],
        source=source,
    )
    by_requester = subject.user_id in {record.requester_id, record.on_behalf_of_id}
    update = _staff_public(kind, chosen, by_requester=by_requester)
    if first or update:
        record = await _stamp_first_response(session, record, source, first=first, update=update)
    for user_id in mentioned:
        await followers.follow(
            session, record, user_id, reason=FollowReason.MENTIONED, source=source
        )
    await record_event(
        session,
        WorkItemConversationAdded(
            work_item_id=record.id,
            entry_id=entry.id,
            kind=kind,
            visibility=chosen,
            delivery_state=state,
            first_response=first,
            mentioned_ids=mentioned,
        ),
        aggregate_id=entry.id,
        aggregate_version=entry.version,
    )
    follow_up = None
    if kind == EntryKind.REPLY and subject.user_id in {record.requester_id, record.on_behalf_of_id}:
        follow_up = await items.on_requester_reply(
            session, subject, wtype, record, body=clean, source=source, holders=policy
        )
    names = await user_contacts(
        session, [str(u) for u in (*not_notified, subject.user_id, *mentioned)]
    )
    return Added(entry, not_notified, names, follow_up)


async def add_requester_comment(  # noqa: PLR0913 - the comment and who sent it how, explicit
    session: AsyncSession,
    record: WorkItem,
    body: str,
    *,
    author_id: uuid.UUID,
    source: Source,
    automatic: bool = False,
) -> WorkItemConversation:
    """The requester's own words as a public reply (a rejected resolution, REQ-INC-096 AC2).

    The caller checked that the signed-in person is the record's requester; this adds no
    permission check of its own and moves nothing (the caller made the move).
    """
    clean = sanitize_html(body)
    state, reason = delivery_for(
        EntryKind.REPLY,
        inbound=reply_is_inbound(author_id, {record.requester_id, record.on_behalf_of_id}, source),
        email_channel=await email_channel_configured(session),
    )
    entry = await ConversationRepository(session).add(
        WorkItemConversation(
            work_item_id=record.id,
            kind=EntryKind.REPLY,
            visibility=Visibility.PUBLIC,
            reply_mode=ReplyMode.REPLY,
            body=clean,
            recipients=None,
            delivery_state=state,
            delivery_updated_at=None if state is None else datetime.now(UTC),
            delivery_reason=reason,
            first_response=False,
            mentioned_ids=[],
            automatic=automatic,
            # The author, also where no request sets app.user_id (the mail worker): the
            # timeline names them and their files may go on their own reply (WP-024 s2).
            created_by=author_id,
            updated_by=author_id,
        )
    )
    await record_changes(
        session,
        record_type=followers.RECORD_TYPE,
        record_id=record.id,
        version=record.version,
        kind="child_added",
        changes=[
            Change("conversation_entry", None, _entry_code(EntryKind.REPLY, Visibility.PUBLIC))
        ],
        source=source,
    )
    await record_event(
        session,
        WorkItemConversationAdded(
            work_item_id=record.id,
            entry_id=entry.id,
            kind=EntryKind.REPLY,
            visibility=Visibility.PUBLIC,
            delivery_state=state,
            first_response=False,
            mentioned_ids=[],
            automatic=automatic,
        ),
        aggregate_id=entry.id,
        aggregate_version=entry.version,
    )
    return entry


async def add_system_entry(  # noqa: PLR0913 - the entry and who it is by, explicit
    session: AsyncSession,
    record: WorkItem,
    *,
    author_id: uuid.UUID,
    kind: EntryKind,
    visibility: Visibility,
    text: str,
    mentioned: Sequence[uuid.UUID] = (),
    source: Source,
) -> WorkItemConversation:
    """An entry another service writes in a person's name, from plain text (WP-047a S3a).

    An approver's question (REQ-SR-037): a public reply to the requester (mailed as any reply
    is) or a private note that mentions the technician. The caller checked who may write it;
    this adds no permission check and moves nothing.
    """
    body = sanitize_html(
        "".join(f"<p>{html.escape(line)}</p>" for line in text.splitlines() if line.strip())
    )
    state, reason = delivery_for(
        kind,
        inbound=kind == EntryKind.REPLY
        and reply_is_inbound(author_id, {record.requester_id, record.on_behalf_of_id}, source),
        email_channel=kind == EntryKind.REPLY and await email_channel_configured(session),
    )
    entry = await ConversationRepository(session).add(
        WorkItemConversation(
            work_item_id=record.id,
            kind=kind,
            visibility=visibility,
            reply_mode=ReplyMode.REPLY if kind == EntryKind.REPLY else None,
            body=body,
            recipients=None,
            delivery_state=state,
            delivery_updated_at=None if state is None else datetime.now(UTC),
            delivery_reason=reason,
            first_response=False,
            mentioned_ids=list(mentioned),
            created_by=author_id,
            updated_by=author_id,
        )
    )
    await record_changes(
        session,
        record_type=followers.RECORD_TYPE,
        record_id=record.id,
        version=record.version,
        kind="child_added",
        changes=[Change("conversation_entry", None, _entry_code(kind, visibility))],
        source=source,
    )
    await record_event(
        session,
        WorkItemConversationAdded(
            work_item_id=record.id,
            entry_id=entry.id,
            kind=kind,
            visibility=visibility,
            delivery_state=state,
            first_response=False,
            mentioned_ids=list(mentioned),
        ),
        aggregate_id=entry.id,
        aggregate_version=entry.version,
    )
    return entry


@dataclass(frozen=True)
class RequesterReply:
    """What a requester's reply from outside made: its entry, and a follow-up record if any.

    The entry's ID lets the channel attach what came with the reply to it (mail attachments,
    WP-024); the follow-up's ID is told to the sender.
    """

    entry_id: uuid.UUID
    follow_up: WorkItem | None


async def add_requester_reply(  # noqa: PLR0913 - the reply and its context, explicit
    session: AsyncSession,
    wtype: WorkItemType,
    record: WorkItem,
    *,
    body: str,
    source: Source,
    automatic: bool,
    subject: Subject,
    holders: items.PermissionHolders,
) -> RequesterReply:
    """A reply by the record's requester from outside the console (e-mail WP-024, portal WP-028).

    Only the requester or the person it is for (else 404, as for a record they cannot see; staff
    reply through `add_entry` as themselves). The reply is public and in their name; then the
    record moves as for any requester reply (WP-020f): resumed when waiting on them, reopened
    within the window, or followed by a new record. Both the entry and any follow-up are
    returned. An automatic reply (out-of-office) is recorded and does nothing else.
    """
    if subject.user_id not in {record.requester_id, record.on_behalf_of_id}:
        raise NotFound(code=f"{wtype.code}_not_found")
    entry = await add_requester_comment(
        session, record, body, author_id=subject.user_id, source=source, automatic=automatic
    )
    if automatic:
        return RequesterReply(entry.id, None)
    follow_up = await items.on_requester_reply(
        session, subject, wtype, record, body=sanitize_html(body), source=source, holders=holders
    )
    return RequesterReply(entry.id, follow_up)


async def _entry(
    session: AsyncSession, record: WorkItem, entry_id: uuid.UUID
) -> WorkItemConversation:
    entry: WorkItemConversation | None = await session.scalar(
        select(WorkItemConversation).where(
            WorkItemConversation.id == entry_id,
            WorkItemConversation.work_item_id == record.id,
            WorkItemConversation.deleted_at.is_(None),
        )
    )
    if entry is None:
        raise NotFound(code="conversation_entry_not_found")
    return entry


async def change_visibility(  # noqa: PLR0913 - the entry, its version and the context, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    entry_id: uuid.UUID,
    *,
    visibility: Visibility,
    expected_version: int,
    source: Source,
) -> WorkItemConversation:
    """Make a note public or private (REQ-INC-061 AC3; the UI asks first). Replies stay public."""
    record = await items.record_for_action(session, subject, wtype, "reply", record_id)
    entry = await _entry(session, record, entry_id)
    if entry.kind != EntryKind.NOTE:
        raise items.field_errors([("visibility", "replies_are_public")])
    if entry.visibility == visibility:
        if entry.version != expected_version:
            raise items.stale(entry.version, expected_version)
        return entry
    before = entry.visibility
    changes: dict[str, Any] = {"visibility": visibility}
    cat = await load_catalogue(session, wtype)
    first = stamps_first_response(
        EntryKind.NOTE,
        visibility,
        counted=cat.first_response_on,
        already_stamped=record.first_responded_at is not None,
        by_requester=entry.created_by in {record.requester_id, record.on_behalf_of_id},
    )
    if first:
        changes["first_response"] = True
    updated = await ConversationRepository(session).update(
        entry.id, expected_version=expected_version, changes=changes
    )
    await record_changes(
        session,
        record_type=followers.RECORD_TYPE,
        record_id=record.id,
        version=record.version,
        kind="child_changed",
        changes=[Change("note_visibility", before, visibility)],
        source=source,
    )
    # A note made public by staff is a public update too (REQ-SLA-006).
    update = visibility == Visibility.PUBLIC and _staff_public(
        EntryKind.NOTE,
        visibility,
        by_requester=entry.created_by in {record.requester_id, record.on_behalf_of_id},
    )
    if first or update:
        await _stamp_first_response(session, record, source, first=first, update=update)
    await record_event(
        session,
        WorkItemConversationVisibilityChanged(
            work_item_id=record.id,
            entry_id=updated.id,
            kind=updated.kind,
            visibility=visibility,
            from_visibility=before,
        ),
        aggregate_id=updated.id,
        aggregate_version=updated.version,
    )
    return updated


# --- followers ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Followers:
    """Who follows a record, and what the caller may do about it."""

    rows: list[WorkItemFollower]
    names: dict[str, tuple[str, str]]
    may_manage: bool
    is_assignee: bool


async def list_followers(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, record_id: uuid.UUID
) -> Followers:
    """Followers, oldest first, with names (anyone who may see the record may see them)."""
    record = await items.visible_record(session, subject, wtype, record_id)
    rows = await followers.of_record(session, record.id)
    return Followers(
        rows=rows,
        names=await user_contacts(session, [str(r.user_id) for r in rows]),
        may_manage=await items.may(session, subject, wtype, "manage_followers", record.id),
        is_assignee=record.technician_id == subject.user_id,
    )


async def add_follower(  # noqa: PLR0913 - the person and the context, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    source: Source,
    policy: Subjects,
) -> Followers:
    """Follow it yourself (needs view), or add someone (manage_followers; they must see it)."""
    if user_id == subject.user_id:
        record = await items.visible_record(session, subject, wtype, record_id)
        await followers.follow(session, record, user_id, reason=FollowReason.SELF, source=source)
    else:
        record = await items.record_for_action(
            session, subject, wtype, "manage_followers", record_id
        )
        if not await _may_see(session, policy, subject, wtype, user_id, record.id):
            # Following never gives access (REQ-INC-063); sharing (REQ-INC-056) comes in V1.
            raise items.field_errors([("user_id", "cannot_see_record")])
        await followers.follow(session, record, user_id, reason=FollowReason.ADDED, source=source)
    return await list_followers(session, subject, wtype, record_id)


async def remove_follower(  # noqa: PLR0913 - the person and the context, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    source: Source,
) -> Followers:
    """Unfollow yourself, or remove someone: the assignee or manage_followers (REQ-INC-151 AC4)."""
    record = await items.visible_record(session, subject, wtype, record_id)
    if subject.user_id not in {user_id, record.technician_id}:
        record = await items.record_for_action(
            session, subject, wtype, "manage_followers", record_id
        )
    row = await followers.current(session, record.id, user_id)
    if row is None:
        raise NotFound(code="follower_not_found")
    await followers.unfollow(session, record, row, source=source)
    if user_id == subject.user_id and not await items.may(
        session, subject, wtype, "view", record.id
    ):
        # They stopped following what they could only see by following it: nothing to show.
        return Followers(rows=[], names={}, may_manage=False, is_assignee=False)
    return await list_followers(session, subject, wtype, record_id)


async def mentionable(  # noqa: PLR0913, PLR0917 - search options, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    holders: items.PermissionHolders,
    policy: Subjects,
    *,
    search: str | None,
    limit: int,
) -> list[tuple[uuid.UUID, str, str, bool]]:
    """Staff to mention or add as followers: (id, name, email, may see this record)."""
    record = await items.visible_record(session, subject, wtype, record_id)
    found = await holders.holders(
        session, subject.tenant_id, wtype.permission("view"), search=search, limit=limit
    )
    contacts = await user_contacts(session, [str(u) for u, _ in found])
    result: list[tuple[uuid.UUID, str, str, bool]] = []
    for user_id, name in found:
        sees = await _may_see(session, policy, subject, wtype, user_id, record.id)
        result.append((user_id, name, contacts.get(str(user_id), (name, ""))[1], sees))
    return result


async def check_typing(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, record_id: uuid.UUID
) -> None:
    """Typing signals need the record to be visible (the API then publishes, nothing stored)."""
    await items.visible_record(session, subject, wtype, record_id)


# --- personal counters (REQ-INC-128) -------------------------------------------------------------


async def counters(
    session: AsyncSession, subject: Subject, wtype: WorkItemType, *, zone: tzinfo
) -> list[tuple[str, int, bool]]:
    """(counter, count up to COUNT_CAP, capped), in the fixed order.

    Each counter is also a list view of the same code, so the list it opens has exactly the
    counted rows (REQ-INC-128 AC2).
    """
    predicates = await items.views_for(session, subject, zone=zone)
    base = items.staff_rows(subject, wtype)
    found: list[tuple[str, int, bool]] = []
    for code in items.counter_codes(wtype):
        limited = (
            base.where(predicates[code]).with_only_columns(WorkItem.id).limit(items.COUNT_CAP + 1)
        )
        total = int(await session.scalar(select(func.count()).select_from(limited.subquery())) or 0)
        found.append((code, min(total, items.COUNT_CAP), total > items.COUNT_CAP))
    return found


# --- reply templates: service/text_templates.py (WP-046a S5a) -------------------------------------


def require_view(subject: Subject, wtype: WorkItemType) -> None:
    """Templates are read by anyone who may view the type's records."""
    if not subject.holds(wtype.permission("view")):
        raise PermissionDenied(
            params={"permission": wtype.permission("view"), "reason": "no_permission"}
        )


async def automated_note(  # noqa: PLR0913 - the record, the text and who adds it, explicit
    session: AsyncSession,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    text: str,
    *,
    ref: Mapping[str, Any],
    cause_id: uuid.UUID,
    source: Source = "rule",
) -> None:
    """A trigger's private note (REQ-RUL-010): plain text, history names the trigger."""
    record = await items.automation_record(session, wtype, record_id)
    body = sanitize_html(
        "".join(f"<p>{html.escape(line)}</p>" for line in text.splitlines() if line.strip())
    )
    entry = await ConversationRepository(session).add(
        WorkItemConversation(
            work_item_id=record.id,
            kind=EntryKind.NOTE,
            visibility=Visibility.PRIVATE,
            reply_mode=None,
            body=body,
            recipients=None,
            delivery_state=None,
            delivery_reason=None,
            first_response=False,
            mentioned_ids=[],
        )
    )
    await record_changes(
        session,
        record_type=followers.RECORD_TYPE,
        record_id=record.id,
        version=record.version,
        kind="child_added",
        changes=[
            Change("conversation_entry", None, _entry_code(EntryKind.NOTE, Visibility.PRIVATE))
        ],
        source=source,
        automation_ref=dict(ref),
    )
    await record_event(
        session,
        WorkItemConversationAdded(
            work_item_id=record.id,
            entry_id=entry.id,
            kind=EntryKind.NOTE,
            visibility=Visibility.PRIVATE,
        ),
        aggregate_id=entry.id,
        aggregate_version=entry.version,
        causation_id=cause_id,
    )
