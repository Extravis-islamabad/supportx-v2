"""The incidents a person may open among some IDs, named as they would see them (WP-065 B6).

For another module that links its own records to incidents a person chose and names them back
(lane B's contract lines: "this call-out was INC-1042"). Rule e: it never reads work_items'
tables; it asks here. Agreed with lane C (rule 8, 2026-12-24):

- exactly what opening the incident allows (GET /incidents/{id}): the staff list's scope
  (`staff_rows`: the type's view permission in scope, trash excluded) and then the record's own
  view check (`_may`, as the detail route's `_visible`), so nothing the detail would refuse is
  named here;
- the subject line as field access shows it (ADR-047): hidden or masked for this person, it is
  None and only the display ID is given;
- without incidents.view: {} without a query. Staff scope only: a requester gets {} even for
  their own incidents (the portal's rules are not this port's);
- only visible IDs are keys: an unknown, deleted, out-of-scope or other tenant's ID is simply
  absent, never a placeholder, so a caller cannot probe which IDs exist;
- at most MAX_IDS per call (the per-record check is one query each): a caller with more asks in
  batches.
"""

import uuid
from collections.abc import Sequence

from sqlalchemy import bindparam, func
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.types import Uuid

from app.modules.identity_access import Subject
from app.modules.work_items.domain import field_access as field_rules
from app.modules.work_items.domain.types import INCIDENT
from app.modules.work_items.infra.models import WorkItem
from app.modules.work_items.service.work_items import _may, hidden_fields, staff_rows

MAX_IDS = 1_000
SUBJECT = "subject"


class TooManyIds(ValueError):
    """More IDs than one call takes (MAX_IDS)."""


async def visible_incidents(
    session: AsyncSession, subject: Subject, ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, tuple[str, str | None]]:
    """{id: (display ID, subject or None)} of the incidents among `ids` this person may open."""
    if not subject.holds(INCIDENT.permission("view")):
        return {}
    unique = list(dict.fromkeys(ids))
    if len(unique) > MAX_IDS:
        raise TooManyIds(str(MAX_IDS))
    if not unique:
        return {}
    rows = await session.execute(
        staff_rows(subject, INCIDENT)
        .where(WorkItem.id == func.any(bindparam("ids", unique, type_=ARRAY(Uuid))))
        .with_only_columns(WorkItem.id, WorkItem.display_id, WorkItem.subject)
    )
    found: dict[uuid.UUID, tuple[str, str | None]] = {}
    for row in rows:
        # The detail route's own check, so a narrower rule than the list's scope still holds.
        if not await _may(session, subject, INCIDENT, "view", row.id):
            continue
        unseen = field_rules.unseen(
            subject.field_access,
            INCIDENT.code.value,
            also_hidden=await hidden_fields(session, subject, INCIDENT, row.id),
        )
        shown = None if SUBJECT in unseen.hidden or SUBJECT in unseen.masked else row.subject
        found[row.id] = (row.display_id, shown)
    return found


__all__ = ["MAX_IDS", "TooManyIds", "visible_incidents"]
