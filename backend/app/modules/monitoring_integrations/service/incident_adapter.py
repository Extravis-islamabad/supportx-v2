"""The incident port's real entry point: work items' public API from #647 (WP-053 S7a, D-050).

A thin adapter, nothing more: the port's types in, #647's keyword calls out, #647's refusals
back as the port's (`IncidentRefused`, labelled code). `register()` wires it at the module's
startup; a test's stand-in replaces it, and with nothing registered every path refuses with
`monitoring_incidents_not_available`.

The session must already run as the connection's service account (`problems.handle` opens it
so); #647 checks it is the actor's own and refuses a mismatch as a programming error.
"""

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import work_items
from app.modules.identity_access import Subject
from app.modules.monitoring_integrations.service.incident_port import (
    SOURCE_KIND,
    IncidentRef,
    IncidentRefused,
    NewIncident,
    register_incident_entry,
)

# #647's closed note codes (its `NoteCode`, which work items doesn't export: the same literals);
# anything else would be our bug, so it's dropped here, never sent.
_Note = Literal[
    "external_problem.opened",
    "external_problem.updated",
    "external_problem.recovered",
    "external_problem.recovered_kept_open",
    "external_problem.unmapped_device",  # #680: a device with no matching CI (no count, no names)
]
_NOTE_CODES: dict[str, _Note] = {
    "external_problem.opened": "external_problem.opened",
    "external_problem.updated": "external_problem.updated",
    "external_problem.recovered": "external_problem.recovered",
    "external_problem.recovered_kept_open": "external_problem.recovered_kept_open",
    "external_problem.unmapped_device": "external_problem.unmapped_device",
}


def _source(connection_id: uuid.UUID) -> work_items.ExternalSource:
    return work_items.ExternalSource(kind=SOURCE_KIND, source_id=connection_id)


def _ref(found: work_items.ExternalRecordRef) -> IncidentRef:
    return IncidentRef(found.record_id, found.display_id, found.created, str(found.decision))


def _maybe(found: work_items.ExternalRecordRef | None) -> IncidentRef | None:
    return None if found is None else _ref(found)


def _notes(codes: Sequence[str]) -> list[_Note]:
    return [_NOTE_CODES[c] for c in codes if c in _NOTE_CODES]


class WorkItemsIncidentEntry:
    """`IncidentEntry` over work items' `create_from_external_problem` and its two siblings."""

    async def create(
        self, session: AsyncSession, actor: Subject, incident: NewIncident
    ) -> IncidentRef:
        """Make the problem's incident once (`exists` for a key already made)."""
        try:
            found = await work_items.create_from_external_problem(
                session,
                actor=actor,
                source=_source(incident.connection_id),
                external_id=incident.external_id,
                version=incident.version,
                template_id=incident.template_id,
                priority=incident.priority,
                group_id=incident.group_id,
                ci_ids=list(incident.ci_ids),
                subject=incident.subject,
                opened_at=incident.opened_at,
                note_codes=_notes(incident.note_codes),
                requester_id=incident.requester_id,
                problem_code=incident.problem_code,
                site_id=incident.site_id,  # INT-045
            )
        except work_items.ExternalProblemRefused as refused:
            raise IncidentRefused(refused.code) from None
        return _ref(found)

    async def update(  # noqa: PLR0913 - the port's keyword contract
        self,
        session: AsyncSession,
        actor: Subject,
        *,
        connection_id: uuid.UUID,
        external_id: str,
        version: int,
        priority: str | None,
        subject: str | None,
    ) -> IncidentRef | None:
        """A newer version's changes on the open incident; None for a problem never made."""
        try:
            found = await work_items.update_from_external_problem(
                session,
                actor=actor,
                source=_source(connection_id),
                external_id=external_id,
                version=version,
                priority=priority,
                subject=subject,
            )
        except work_items.ExternalProblemRefused as refused:
            raise IncidentRefused(refused.code) from None
        return _maybe(found)

    async def recovered(  # noqa: PLR0913 - the port's keyword contract
        self,
        session: AsyncSession,
        actor: Subject,
        *,
        connection_id: uuid.UUID,
        external_id: str,
        version: int,
        recovered_at: datetime,
        resolve: bool,
    ) -> IncidentRef | None:
        """D-194/D-050: resolve when asked and untouched; a worked one keeps a note, told."""
        try:
            found = await work_items.external_problem_recovered(
                session,
                actor=actor,
                source=_source(connection_id),
                external_id=external_id,
                version=version,
                recovered_at=recovered_at,
                resolve=resolve,
            )
        except work_items.ExternalProblemRefused as refused:
            raise IncidentRefused(refused.code) from None
        return _maybe(found)


def register() -> None:
    """Wire the real entry point (the module's startup)."""
    register_incident_entry(WorkItemsIncidentEntry())


__all__ = ["WorkItemsIncidentEntry", "register"]
