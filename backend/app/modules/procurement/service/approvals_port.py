"""The approvals engine as procurement reaches it (ADR-060, wiring note; WP-065 B2).

ADR-060 has the owning module call work_items' approval port. Procurement can't import work_items
(work_items imports assets, which imports procurement: a cycle at import), so the direction is
inverted, as for B3's approvers lookup: work_items registers ONE engine here at import, and
procurement calls it. The shapes below are procurement's own (no work_items type crosses); the
engine's adapter (work_items, lane C's review) maps them to its ApprovalSubject, StageSpec,
SubjectPolicy and ApprovalSummary.

**No engine registered fails CLOSED:** a submit that needs approval is refused
(`approvals_unavailable`), and receiving's separation check refuses too; nothing is ever
approved because the engine wasn't there.
"""

import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict


@dataclass(frozen=True, slots=True)
class ApprovalRequestSubject:
    """What is being approved: the engine's ApprovalSubject, procurement's shape."""

    kind: str
    id: uuid.UUID
    title: str
    display_id: str
    requester_id: uuid.UUID
    for_id: uuid.UUID | None = None


@dataclass(frozen=True, slots=True)
class ApprovalStagePlan:
    """One stage: its people (roles and groups already resolved) and its rule code."""

    approvers: tuple[uuid.UUID, ...]
    rule: str = "any"  # any | all | majority


@dataclass(frozen=True, slots=True)
class SummaryLineOut:
    """One fact for the approvals inbox: a label key and string params (rule d)."""

    key: str
    params: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ApprovalSummaryOut:
    """A subject as the approvals inbox shows it (ADR-060 §6)."""

    title: str
    icon: str
    console_link: str | None = None
    portal_link: str | None = None
    amount: str | None = None
    currency: str | None = None
    lines: tuple[SummaryLineOut, ...] = ()


@dataclass(frozen=True, slots=True)
class ApprovalRoundRow:
    """One row of an order's approval round, as its page shows it (never a comment)."""

    approval_id: uuid.UUID
    stage: int
    rule: str  # any | all | majority
    approver_id: uuid.UUID | None  # None: the approval administrators
    on_behalf_of_id: uuid.UUID | None  # a delegate holds it for this person
    state: str  # pending | approved | rejected | ...
    decided_at: datetime | None
    decided_by: uuid.UUID | None
    version: int
    comments_required: bool


@dataclass(frozen=True, slots=True)
class ApprovalRound:
    """An order's latest approval round (B2-UI): opened rows, stages still to open, the viewer's.

    `mine` is set only when the engine would accept the viewer's decision now (an approver or
    their active delegate, never the order's own side): the page offers Approve/Reject then.
    """

    round: int
    rows: tuple[ApprovalRoundRow, ...]
    planned: tuple[ApprovalStagePlan, ...]
    mine: ApprovalRoundRow | None


SummariesPort = Callable[
    [AsyncSession, object, Sequence[uuid.UUID]], Awaitable[Mapping[uuid.UUID, ApprovalSummaryOut]]
]


@dataclass(frozen=True, slots=True)
class ApprovalEngine:
    """The engine's operations procurement uses (work_items' subject approvals)."""

    # (session, by, subject, stages) -> the round opened
    request: Callable[
        [AsyncSession, uuid.UUID | None, ApprovalRequestSubject, Sequence[ApprovalStagePlan]],
        Awaitable[int],
    ]
    # (session, by, subject) -> whether a pending approval was ended
    cancel: Callable[[AsyncSession, uuid.UUID | None, ApprovalRequestSubject], Awaitable[bool]]
    # (session, kind, subject_id) -> who approved its latest round (B3's separation of duties)
    approvers_of: Callable[[AsyncSession, str, uuid.UUID], Awaitable[frozenset[uuid.UUID]]]
    # (session, kind, subject_id, viewer) -> its latest round for its page (B2-UI), or None
    round_of: Callable[[AsyncSession, str, uuid.UUID, object], Awaitable[ApprovalRound | None]]
    # (kind, money, audit_action, summaries) -> None: the kind's policy, once
    register_kind: Callable[[str, bool, str, SummariesPort | None], None]


@dataclass(frozen=True, slots=True)
class _Kind:
    kind: str
    money: bool
    audit_action: str
    summaries: SummariesPort | None


_ENGINE: list[ApprovalEngine] = []
_KINDS: list[_Kind] = []


def register_approval_engine(engine: ApprovalEngine) -> None:
    """work_items, once at import; procurement's kinds are registered with it at once."""
    _ENGINE[:] = [engine]
    for k in _KINDS:
        engine.register_kind(k.kind, k.money, k.audit_action, k.summaries)


def approval_kind(
    kind: str, *, money: bool, audit_action: str, summaries: SummariesPort | None
) -> None:
    """Procurement's own kinds (purchase orders), registered whenever the engine arrives."""
    entry = _Kind(kind, money, audit_action, summaries)
    _KINDS[:] = [k for k in _KINDS if k.kind != kind] + [entry]
    if _ENGINE:
        _ENGINE[0].register_kind(kind, money, audit_action, summaries)


def engine() -> ApprovalEngine:
    """The registered engine, or refused: never approve because it isn't there (fails closed)."""
    if not _ENGINE:
        raise Conflict(code="approvals_unavailable")
    return _ENGINE[0]


def engine_or_none() -> ApprovalEngine | None:
    """For tests and the wiring check."""
    return _ENGINE[0] if _ENGINE else None
