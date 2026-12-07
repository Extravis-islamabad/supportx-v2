"""The way into incidents: lane A's entry point (#647, D-050), behind a port (WP-053 S7a).

monitoring_integrations never writes work items itself. It hands each problem to work items'
public entry point, which makes, updates or resolves the incident as the connection's service
account, idempotently by (source, external ID). The module's startup registers the adapter over
#647's API (`incident_adapter.register`); with nothing registered, every path that would make an
incident refuses with `monitoring_incidents_not_available`.

The contract is lane A's, agreed 2026-11-25 and final in #647's build notes:
- the session runs **as the service account** (`TenantContext(tenant, user_id=account)`), the
  same person as `actor`;
- one incident per problem for life; an equal or older version changes nothing; a merge is
  followed to the survivor; nothing is reopened;
- a refusal is labelled (`template_unusable`, `ci_not_linkable`, `group_gone`,
  `priority_unknown`, `requester_unusable`), never a 500;
- note codes are lane A's closed set (`external_problem.opened` / `.updated` / `.recovered` /
  `.recovered_kept_open`); anything else is a caller bug there.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Final, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity_access import Subject

NOT_AVAILABLE = "monitoring_incidents_not_available"  # labelled: no entry point yet
SOURCE_KIND: Final = "monetx"  # a literal: work items' closed source kinds (#647)
NOTE_OPENED = "external_problem.opened"
NOTE_UPDATED = "external_problem.updated"


@dataclass(frozen=True, slots=True)
class IncidentRef:
    """What the entry point did: the incident (the survivor after a merge) and its decision."""

    record_id: uuid.UUID | None
    display_id: str | None
    created: bool
    decision: str  # created, exists, stale_version, updated, resolved, noted, closed_noop, …


class IncidentRefused(Exception):
    """The entry point's labelled refusal (its code), recorded as the problem's decision."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class NewIncident:
    """A problem's incident, as monitoring_integrations asks for it (codes and IDs)."""

    connection_id: uuid.UUID
    external_id: str
    version: int
    template_id: uuid.UUID
    priority: str
    group_id: uuid.UUID | None
    ci_ids: Sequence[uuid.UUID]
    subject: str  # MonetX's title, plain text: work items sanitises and caps it
    opened_at: datetime
    requester_id: uuid.UUID | None
    problem_code: str | None  # our closed list's kind, for the empty-title fallback
    note_codes: tuple[str, ...] = ()  # lane A's closed set only (`external_problem.*`)
    # INT-045: the site the connection's site map (or the policy's default) gives; work items
    # checks it is live and drops it (with `external_problem.site_unknown`) when it isn't.
    site_id: uuid.UUID | None = None


class IncidentEntry(Protocol):
    """Work items' entry point, as this module uses it (lane A's #647 contract)."""

    async def create(
        self, session: AsyncSession, actor: Subject, incident: NewIncident
    ) -> IncidentRef:
        """Make the problem's incident once (`exists` for a key already made)."""
        ...

    async def update(  # noqa: PLR0913 - the key, the version and the two changes, explicit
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
        ...

    async def recovered(  # noqa: PLR0913 - the key, the version and what to do, explicit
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
        """Recovery: resolve when asked and untouched, else a note (lane A decides which)."""
        ...


_ENTRY: list[IncidentEntry] = []


def register_incident_entry(entry: IncidentEntry) -> None:
    """Wire the entry point (the adapter over work items' public API, or a test's stand-in)."""
    _ENTRY[:] = [entry]


def clear_incident_entry() -> None:
    """Tests only: back to none."""
    _ENTRY.clear()


def incident_entry() -> IncidentEntry | None:
    """The registered entry point, or None (then no incident is ever made)."""
    return _ENTRY[0] if _ENTRY else None


__all__ = [
    "NOT_AVAILABLE",
    "IncidentEntry",
    "IncidentRef",
    "IncidentRefused",
    "NewIncident",
    "clear_incident_entry",
    "incident_entry",
    "register_incident_entry",
]
