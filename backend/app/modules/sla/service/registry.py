"""Record types that have SLAs (WP-025; wp-025-plan.md §3.1, the same pattern as automation).

The sla module never reads work-item tables. A record type registers here when its module is
imported: the fields its policy conditions may use (the shared filter DSL), and nothing else.
Inside a save, the owning module passes a snapshot of the record (field name -> value) to
`sla.on_change`, which returns what to stamp on the record. So `sla` never imports `work_items`.
"""

import enum
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.api.filters import ResourceFields

if TYPE_CHECKING:
    from app.modules.sla.domain.escalation import Level

# The snapshot keys the clock itself reads (beyond the condition fields).
PRIORITY = "priority"
SITE = "site_id"
GROUP = "group_id"
STATUS_CATEGORY = "status_category"
STATUS = "status"
FIRST_RESPONDED_AT = "first_responded_at"
# REQ-SLA-006: a staff member's last public reply or public note (never the requester's).
LAST_PUBLIC_UPDATE_AT = "last_public_update_at"

Snapshot = Mapping[str, Any]


@dataclass(frozen=True)
class Fired:
    """One thing the waker fired on a record: a warning, a breach or an escalation level."""

    what: str  # "warning", "breached", "escalated"
    kind: str  # the target kind
    position: int | None = None  # the level, for "escalated"
    run_id: uuid.UUID | None = None
    skipped: bool = False
    # D-201: the level ran and notified, but its actions were skipped (licence read-only).
    actions_skipped: bool = False


class FiredHook(Protocol):
    """The owning module stamps the record: SLA columns, history from source "sla", an event."""

    async def __call__(  # noqa: D102 - the protocol's one call, documented on the class
        self,
        session: AsyncSession,
        record_id: uuid.UUID,
        columns: Mapping[str, Any],
        fired: list[Fired],
        *,
        now: datetime,
    ) -> None: ...


class LockHook(Protocol):
    """The owning module locks the record row (FOR UPDATE).

    Every path locks the record before its clocks: the owning module's saves before calling
    `on_change`, the waker through this hook before `fire` locks the clocks. One order, so a
    save and a firing on the same record never deadlock.
    """

    async def __call__(  # noqa: D102 - the protocol's one call, documented on the class
        self, session: AsyncSession, record_id: uuid.UUID
    ) -> None: ...


class RecordState(enum.StrEnum):
    """Whether a record's clocks may fire now (the owning module says)."""

    LIVE = "live"
    TRASHED = "trashed"  # in the trash: nothing fires until it is restored, as it was
    GONE = "gone"  # erased or never there: its clocks are stopped for good


class RecordStateHook(Protocol):
    """The owning module says whether the record is live, in the trash or gone."""

    async def __call__(  # noqa: D102 - the protocol's one call, documented on the class
        self, session: AsyncSession, record_id: uuid.UUID
    ) -> RecordState: ...


class ReapplyHook(Protocol):
    """The owning module re-runs the record's SLA with `on_change(..., reapply=True)`.

    It locks the record, stamps the new SLA columns and writes one history entry (REQ-SLA-031
    AC2). Returns whether the record was re-applied; False when it is closed, trashed or gone.
    """

    async def __call__(  # noqa: D102 - the protocol's one call, documented on the class
        self, session: AsyncSession, record_id: uuid.UUID, *, actor: uuid.UUID, now: datetime
    ) -> bool: ...


class TestSnapshotHook(Protocol):
    """A record as its SLA sees it, for a test (REQ-SLA-032): its ID or display ID ("INC-12").

    None when it does not exist or the person may not see it (the same answer either way).
    """

    async def __call__(  # noqa: D102 - the protocol's one call, documented on the class
        self,
        session: AsyncSession,
        subject: Any,  # noqa: ANN401 - identity's Subject
        ref: str,
    ) -> Mapping[str, Any] | None: ...


class ActionsHook(Protocol):
    """The owning module runs a level's actions; one outcome per action, never raising."""

    async def __call__(  # noqa: D102 - the protocol's one call, documented on the class
        self, session: AsyncSession, record_id: uuid.UUID, level: "Level", *, now: datetime
    ) -> list[dict[str, object]]: ...


@dataclass(frozen=True)
class SlaRecordType:
    """One record type with SLAs."""

    code: str  # "incident"
    fields: ResourceFields  # what conditions may filter on (validated and evaluated in memory)
    priorities: tuple[str, ...]  # its priority codes, highest first ("p1" ... "p4")
    lock_record: LockHook | None = None  # session 3: the record row first, then the clocks
    on_fired: FiredHook | None = None  # session 3: warnings, breaches and levels fired
    run_actions: ActionsHook | None = None  # session 3: a level's actions (REQ-SLA-024)
    # The waker and the safety net ask before firing: a trashed record waits, a gone one's
    # clocks stop (lane B, 2026-11-10: one missing record failed every safety-net run).
    record_state: RecordStateHook | None = None
    # WP-030 s2 (REQ-SR-006): the policy the record itself names (a catalog item's), which wins
    # over condition matching while it exists and is enabled; None: conditions decide.
    preferred_policy: Callable[[Mapping[str, Any]], uuid.UUID | None] | None = None
    # WP-044a (REQ-PRB-008): the type's own fallback targets as (priority, kind, amount, unit,
    # source) codes; None: the incident defaults. Problems have only a resolution target (the
    # target date) in business days, and no first response.
    default_targets: tuple[tuple[str, str, int, str, str], ...] | None = None
    # D-140 Q3: only the resolution target (the target date) counts unless the tenant's
    # `full_sla` setting for the type is on; response targets are refused on save while off.
    target_dates_only: bool = False
    # WP-048a S2 (REQ-SLA-031): re-applying a policy's new version to an open record.
    reapply: ReapplyHook | None = None
    # WP-048a (REQ-SLA-032): an existing record's snapshot for "test which SLA would apply".
    test_snapshot: TestSnapshotHook | None = None


_TYPES: dict[str, SlaRecordType] = {}


def register_record_type(record_type: SlaRecordType) -> None:
    """Called by the owning module when it is imported (idempotent)."""
    _TYPES[record_type.code] = record_type


def record_type(code: str) -> SlaRecordType | None:
    """A registered record type, or None."""
    return _TYPES.get(code)


def record_types() -> list[str]:
    """Every registered record type code."""
    return sorted(_TYPES)
