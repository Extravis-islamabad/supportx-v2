"""Send a notification by hand (REQ-NTF-025, Release 1 scope: the coordinator, 2026-12-09).

From a problem or a change, to the requesters or the technicians of its linked incidents (only
the incidents the sender may see). Each person once:

- **requesters:** one public reply on one of their own incidents, their most recent open one,
  else their most recently resolved one; never a closed one, which a reply would reopen. A
  reply template is filled for that incident, in its requester's language; free text is a reply
  like any other (the same sanitising). A staff public reply: it counts as a public update for
  the SLA (REQ-SLA-006) and may meet a first response. It never changes the incident's status.
- **technicians:** one notice (`WorkItemManualNotice`) on one of their own incidents (chosen
  the same way), sent by the notification engine: access and preferences at send time, the
  delivery log, each person's language.

Only SupportX users chosen from these sets, never a typed address. At most `CAP` people per send,
the count confirmed by the sender before it goes (`expected`). The problem or change keeps a
history entry under the system filter, and the audit log the counts, never an address.
"""

import html
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum

import nh3
from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, Conflict
from app.modules.identity_access import Subject
from app.modules.work_items.domain.conversation import EntryKind, Visibility
from app.modules.work_items.domain.lifecycle import StatusCategory
from app.modules.work_items.domain.parts import LinkKind
from app.modules.work_items.domain.types import INCIDENT, WorkItemType, WorkItemTypeCode
from app.modules.work_items.events import WorkItemManualNotice
from app.modules.work_items.infra.models import WorkItem, WorkItemLink
from app.modules.work_items.service import conversations, text_templates
from app.modules.work_items.service import work_items as items
from app.shared.events import record_event
from app.shared.history import Change, Source, record_changes

CAP = 500  # people per send (the coordinator)
LANGUAGES = ("en", "ar", "ur")
SUBJECT_MAX = 200
_OPEN = frozenset({StatusCategory.OPEN.value, StatusCategory.PAUSED.value})


class NotifySet(StrEnum):
    """Whom a message by hand may go to (Release 1)."""

    LINKED_REQUESTERS = "linked_requesters"
    LINKED_TECHNICIANS = "linked_technicians"


@dataclass(frozen=True)
class Plan:
    """Each person once, with the incident their message goes on."""

    requesters: dict[uuid.UUID, WorkItem] = field(default_factory=dict)
    technicians: dict[uuid.UUID, WorkItem] = field(default_factory=dict)
    left_out: int = 0  # people whose only incidents are closed (a reply would reopen them)

    @property
    def count(self) -> int:
        """How many people it goes to."""
        return len(self.requesters) + len(self.technicians)


def _linked_ids(wtype: WorkItemType, record_id: uuid.UUID) -> Select[uuid.UUID]:
    """The incidents linked to a problem (they are caused by it) or a change (it is for them)."""
    if wtype.code is WorkItemTypeCode.PROBLEM:
        return select(WorkItemLink.source_id).where(
            WorkItemLink.target_id == record_id,
            WorkItemLink.kind == LinkKind.CAUSED_BY.value,
            WorkItemLink.deleted_at.is_(None),
        )
    return select(WorkItemLink.target_id).where(
        WorkItemLink.source_id == record_id,
        WorkItemLink.kind == LinkKind.CHANGE_FOR.value,
        WorkItemLink.deleted_at.is_(None),
    )


def _choose(incidents: Sequence[WorkItem]) -> WorkItem | None:
    """Their most recent open incident, else the most recently resolved; never a closed one."""
    open_ = [i for i in incidents if i.status_category in _OPEN]
    if open_:
        return max(open_, key=lambda i: (i.created_at, i.id))
    resolved = [i for i in incidents if i.status_category == StatusCategory.RESOLVED.value]
    if resolved:
        return max(resolved, key=lambda i: (i.resolved_at or i.created_at, i.id))
    return None


def _by_person(incidents: Iterable[WorkItem], person: str) -> tuple[dict[uuid.UUID, WorkItem], int]:
    grouped: dict[uuid.UUID, list[WorkItem]] = {}
    for incident in incidents:
        who = getattr(incident, person)
        if who is not None:
            grouped.setdefault(who, []).append(incident)
    chosen: dict[uuid.UUID, WorkItem] = {}
    left = 0
    for who, theirs in grouped.items():
        picked = _choose(theirs)
        if picked is None:
            left += 1
        else:
            chosen[who] = picked
    return chosen, left


async def plan(
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    sets: Iterable[NotifySet],
) -> Plan:
    """Who would get the message: each person once (the sender may see the record)."""
    await items.visible_record(session, subject, wtype, record_id)
    linked = list(
        await session.scalars(
            items.staff_rows(subject, INCIDENT).where(
                WorkItem.id.in_(_linked_ids(wtype, record_id))
            )
        )
    )
    wanted = set(sets)
    requesters, left_r = (
        _by_person(linked, "requester_id") if NotifySet.LINKED_REQUESTERS in wanted else ({}, 0)
    )
    technicians, left_t = (
        _by_person(linked, "technician_id") if NotifySet.LINKED_TECHNICIANS in wanted else ({}, 0)
    )
    return Plan(requesters, technicians, left_r + left_t)


def plain(text: str) -> str:
    """Rich text as the plain text a notice carries (no markup reaches a mail as HTML)."""
    return html.unescape(nh3.clean(text.replace("</p>", "</p>\n"), tags=set())).strip()


@dataclass(frozen=True)
class Sent:
    """What went: the counts, for the history, the audit and the answer."""

    requesters: int
    technicians: int
    left_out: int
    skipped: int  # incidents the sender may not reply on (per incident right)


async def send(  # noqa: PLR0913 - the sender, the record and the message, explicit
    session: AsyncSession,
    subject: Subject,
    wtype: WorkItemType,
    record_id: uuid.UUID,
    *,
    sets: Sequence[NotifySet],
    title: str,
    body: str | None,
    template_id: uuid.UUID | None,
    expected: int,
    source: Source,
    policy: conversations.ReplyPolicy,
) -> Sent:
    """Send it (the type's edit right, checked by the route); 409 when the count moved."""
    found = await plan(session, subject, wtype, record_id, sets)
    if found.count != expected:
        raise Conflict(code="notify_count_changed", params={"people": found.count})
    if found.count > CAP:
        raise Conflict(code="notify_too_many", params={"max": CAP, "people": found.count})
    skipped = 0
    for incident in found.requesters.values():
        text = body or ""
        if template_id is not None:
            text = (
                await text_templates.fill_for(session, subject, INCIDENT, template_id, incident.id)
            ).body
        try:
            # Lane B: a refusal never leaves part of a reply written (its own savepoint).
            async with session.begin_nested():
                await conversations.add_entry(
                    session,
                    subject,
                    INCIDENT,
                    incident.id,
                    kind=EntryKind.REPLY,
                    visibility=Visibility.PUBLIC,
                    body=text,
                    reply_mode=None,
                    to=[],
                    cc=[],
                    source=source,
                    policy=policy,
                )
        except AppError:  # a per-incident refusal (the reply right, a closed record) skips it
            skipped += 1
    reached = len(found.requesters) - skipped  # lane B: what went, not what was counted
    by_incident: dict[uuid.UUID, list[str]] = {}
    for person, incident in found.technicians.items():
        by_incident.setdefault(incident.id, []).append(str(person))
    for incident_id, people in by_incident.items():
        texts = {
            language: plain(
                (
                    await text_templates.fill_for(
                        session, subject, INCIDENT, template_id, incident_id, languages=(language,)
                    )
                ).body
                if template_id is not None
                else body or ""
            )
            for language in LANGUAGES
        }
        await record_event(
            session,
            WorkItemManualNotice(
                record_id=incident_id,
                type=INCIDENT.code.value,
                recipient_ids=people,
                subject=dict.fromkeys(LANGUAGES, title[:SUBJECT_MAX]),
                body=texts,
            ),
            aggregate_id=incident_id,
        )
    record = await items.visible_record(session, subject, wtype, record_id)
    await record_changes(
        session,
        record_type="work_item",
        record_id=record_id,
        version=record.version,
        kind="updated",
        changes=[
            Change(
                "manual_notification",
                None,
                {"requesters": reached, "technicians": len(found.technicians)},
            )
        ],
        source=source,
        automation_ref={
            "kind": "manual_notification",
            "sets": sorted(s.value for s in sets),
            "requesters": reached,
            "technicians": len(found.technicians),
        },
    )
    return Sent(reached, len(found.technicians), found.left_out, skipped)
