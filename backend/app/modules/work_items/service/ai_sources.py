"""What the AI features may read of an incident, answered by the module that owns it (WP-038).

The ai module never reads work item tables (§6.1). It asks here, through checks registered at
start-up:

- `may_view_incident`: the record page's own check (scope and record rules, D-052), so AI never
  works on a record the person could not open.
- `conversation_for`: the description, replies and notes as that person sees them on the record
  page (staff see private notes; nothing beyond `timeline`), filtered to the sources the tenant's
  admin chose for summaries. The newest entry's ID tells whether a summary is still current.
- `incident_texts`: subject and description, the text possible duplicates compare (embeddings).
"""

import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Select, false, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound
from app.modules.ai import ConversationEntry, ConversationText
from app.modules.identity_access import Subject, notifiable_people, user_names
from app.modules.organization import support_group_names
from app.modules.work_items.domain import field_access as field_rules
from app.modules.work_items.domain.conversation import EntryKind, Visibility
from app.modules.work_items.domain.plain import plain_text
from app.modules.work_items.domain.types import INCIDENT
from app.modules.work_items.infra.models import WorkItem
from app.modules.work_items.service import conversations
from app.modules.work_items.service import work_items as items
from app.modules.work_items.service.report_names import category_names, status_names
from app.shared.labels import label


async def may_view_incident(session: AsyncSession, subject: Subject, record_id: uuid.UUID) -> bool:
    """Whether the subject may open the incident (the record page's own check)."""
    if not subject.holds(INCIDENT.permission("view")):
        return False
    try:
        await items.visible_record(session, subject, INCIDENT, record_id)
    except NotFound:
        return False
    return True


async def visible_incident_ids(session: AsyncSession, subject: Subject) -> Select[Any]:
    """The live incidents the subject may see, as the list scopes them (REQ-AI-026, S3a).

    Applied by the AI search before ranking, so an incident outside the person's scope never
    takes a place among "similar incidents". Without the view permission: none. The session is
    the AI registry's (other modules' rules read settings); incidents need none.
    """
    del session
    if not subject.holds(INCIDENT.permission("view")):
        return select(WorkItem.id).where(false())
    return items.staff_rows(subject, INCIDENT).with_only_columns(WorkItem.id)


def _wanted(kind: str, visibility: str, sources: Collection[str]) -> bool:
    if kind == EntryKind.REPLY:
        return "replies" in sources
    if visibility == Visibility.PRIVATE:
        return "private_notes" in sources
    return "public_notes" in sources


async def conversation_for(
    session: AsyncSession, subject: Subject, record_id: uuid.UUID, sources: Collection[str]
) -> ConversationText:
    """The incident's text the subject may see, from `sources` (404 when not visible)."""
    timeline = await conversations.timeline(session, subject, INCIDENT, record_id)
    # Display names only: the e-mail addresses beside them (user_contacts) never reach a prompt.
    names = {key: name for key, (name, _email) in timeline.names.items()}
    entries = tuple(
        ConversationEntry(
            kind=e.kind,
            visibility=e.visibility,
            author=names.get(str(e.created_by), "") if e.created_by else "",
            at=e.created_at,
            text=plain_text(e.body),
        )
        for e in timeline.entries
        if _wanted(e.kind, e.visibility, sources)
    )
    last = timeline.entries[-1].id if timeline.entries else None
    record = timeline.record
    context = await _context(session, subject, record, names)
    return ConversationText(
        record_id=record.id,
        display_id=record.display_id,
        title=record.subject,
        description=plain_text(record.description) if "description" in sources else "",
        entries=entries,
        last_entry_id=last,
        names=tuple(sorted({n for n in (*names.values(), context.owner) if n})),
        private_included="private_notes" in sources,
        people=_people(names, record.requester_id),
        requester=context.requester,
        requester_id=record.requester_id,
        requester_language=context.requester_language,
        category=context.category,
        priority=context.priority,
        status=context.status,
        owner=context.owner,
        group=context.group,
    )


@dataclass(frozen=True)
class _Context:
    requester: str
    requester_language: str | None
    category: str
    priority: str
    status: str
    owner: str
    group: str


async def _context(
    session: AsyncSession, subject: Subject, record: WorkItem, names: Mapping[str, str]
) -> _Context:
    """Who asked, in which language, what it is filed as, and who has it.

    Names and labels only, read through the owners' public ports; the prompt is in English, so
    are the labels.
    """
    # English on purpose (lane A agreed): these labels are data inside an English prompt, and
    # the model writes in the conversation's or the requester's language. In the viewer's
    # language they could leak into a reply in another language (Arabic names in English text).
    language = "en"
    # Never more than the record page shows this person: a field their roles hide or mask
    # (ADR-047) is left out (lane A's review).
    unseen = field_rules.unseen(subject.field_access, INCIDENT.code.value).all
    requester, requester_language = "", None
    if "requester_id" not in unseen:
        requester = names.get(str(record.requester_id), "")
        # The requester's chosen language only; their address never leaves this function.
        person = (await notifiable_people(session, [record.requester_id])).get(record.requester_id)
        requester_language = person.language if person is not None else None
    owner = ""
    if record.technician_id is not None and "technician_id" not in unseen:
        owner = (await user_names(session, [str(record.technician_id)])).get(
            str(record.technician_id), ""
        )
    group = ""
    if record.group_id is not None and "group_id" not in unseen:
        group = (await support_group_names(session, [record.group_id])).get(record.group_id, "")
    category = ""
    if record.category_id is not None and "category_id" not in unseen:
        found = await category_names(session, [str(record.category_id)], language, "category")
        category = found.get(str(record.category_id), "")
    status = ""
    if "status" not in unseen:
        status = (await status_names(session, [record.status], language, "status")).get(
            record.status, ""
        )
    priority = "" if "priority" in unseen else label(f"priority.{record.priority}", language)
    return _Context(
        requester=requester,
        requester_language=requester_language,
        category=category,
        priority=priority,
        status=status,
        owner=owner,
        group=group,
    )


def _people(names: Mapping[str, str], requester: uuid.UUID | None) -> tuple[uuid.UUID, ...]:
    """The requester and everyone named, by user ID (WP-059a S4: erasure follows them)."""
    found: set[uuid.UUID] = {requester} if requester is not None else set()
    for key in names:
        try:
            found.add(uuid.UUID(key))
        except ValueError:
            continue
    return tuple(sorted(found))


async def incident_texts(
    session: AsyncSession, ids: Sequence[uuid.UUID]
) -> Mapping[uuid.UUID, Sequence[str]]:
    """Subject and description of live incidents, one piece each (for embeddings)."""
    rows = await session.execute(
        select(WorkItem.id, WorkItem.subject, WorkItem.description).where(
            WorkItem.id.in_(ids),
            WorkItem.type == INCIDENT.code,
            WorkItem.deleted_at.is_(None),
        )
    )
    return {
        record_id: [f"{subject}\n{plain_text(description)}".strip()]
        for record_id, subject, description in rows.all()
    }


async def incident_ids(session: AsyncSession, limit: int) -> list[uuid.UUID]:
    """The newest live incidents' IDs (backfilling the AI index)."""
    rows = await session.scalars(
        select(WorkItem.id)
        .where(WorkItem.type == INCIDENT.code, WorkItem.deleted_at.is_(None))
        .order_by(WorkItem.created_at.desc())
        .limit(limit)
    )
    return list(rows.all())
