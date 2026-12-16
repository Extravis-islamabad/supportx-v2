"""The Target port (ADR-061 §5): how a module takes imported rows into its own records.

Each importing module implements a Target in its own service layer and registers it at import
time. The core never writes a module's table: every row goes through the module's services, so
each record keeps its permission check, history (source `import`), outbox event and audit entry.

The core can't import identity_access (shared infrastructure imports no module), so it hands a
target an `ImportActor` (the person, or the source's system identity) and the target makes its
own Subject from it through identity_access's public interface.
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from dataclasses import field as _field
from typing import Any, Protocol, runtime_checkable

from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.imports.domain import (
    FieldSpec,
    ImportActorType,
    ImportDecision,
    ImportOutcome,
    ImportRunMode,
    ImportTrigger,
    Limits,
)


@dataclass(frozen=True, slots=True)
class ImportActor:
    """Who a run (or a decision) acts as: a person, or a source's system identity.

    A decision on a reviewed row is always a person's (lane B's B3), never the system's.
    """

    tenant_id: uuid.UUID
    actor_type: ImportActorType
    actor_id: uuid.UUID


@dataclass(frozen=True, slots=True)
class RunContext:
    """What a target knows of the run its rows come from."""

    run_id: uuid.UUID
    trigger: ImportTrigger
    source_kind: str
    source_id: uuid.UUID | None
    # Opaque to the core: a scheduled source's scope (lane B's B4: the target refuses a record
    # outside it with `out_of_scope`). Only the scheduler sets it, from the source row.
    scope: Mapping[str, Any]
    mode: ImportRunMode
    match_key: str | None
    dry_run: bool


@dataclass(frozen=True, slots=True)
class RowInput:
    """One row for a target: its number in the source and its values by target field."""

    number: int
    values: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class Problem:
    """Why a row was refused: the field (or column), a code with a label, and its params.

    Never the cell's own text (lane B's §2 and B6: incoming text is personal data).
    """

    field: str
    code: str
    params: Mapping[str, str | int] = _field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class RowResult:
    """What a target did (or, in `check`, would do) with one row."""

    number: int
    outcome: ImportOutcome
    record_id: uuid.UUID | None = None
    problems: Sequence[Problem] = ()
    # needs_review only: what a person needs to decide, target-defined (I4's queue). It holds
    # incoming text, so it is read under B3's rules and blanked by erasure (B6).
    review: Mapping[str, Any] | None = None
    # DSC-018: which source set each attribute. The target keeps it durably on the record; the
    # core keeps a copy only for the run's report.
    sources: Mapping[str, str] = _field(default_factory=dict)


@runtime_checkable
class Target(Protocol):
    """One kind of record a module takes from imports (e.g. `assets.asset`)."""

    code: str
    feature: str  # the entitlement that must be on (checked at create and when a run starts)
    permission: str  # the right to import into it (and to read its runs at scope `all`)
    limits: Limits  # within the core's (domain.Limits)

    def fields(self) -> Sequence[FieldSpec]:
        """The fields it takes, which are required, which can be the match key."""
        ...

    async def prepare(self, session: AsyncSession, actor: ImportActor, context: RunContext) -> Any:  # noqa: ANN401 - the target's own lookups
        """What to look up once per job (names to IDs), for this run only, never shared."""
        ...

    async def check(
        self,
        session: AsyncSession,
        actor: ImportActor,
        context: RunContext,
        prepared: Any,  # noqa: ANN401 - from prepare()
        rows: Sequence[RowInput],
    ) -> Sequence[RowResult]:
        """Each row's problems, or the outcome it would have, without writing anything."""
        ...

    async def apply(
        self,
        session: AsyncSession,
        actor: ImportActor,
        context: RunContext,
        prepared: Any,  # noqa: ANN401 - from prepare()
        rows: Sequence[RowInput],
    ) -> Sequence[RowResult]:
        """The rows through the module's own services.

        A record outside the scope is refused with `out_of_scope`. The core runs it in a
        savepoint (rolled back in a dry run).
        """
        ...

    async def resolve(  # noqa: PLR0913 - the row, its run and the decision, explicit
        self,
        session: AsyncSession,
        actor: ImportActor,
        context: RunContext,
        row: RowInput,
        *,
        decision: ImportDecision,
        merge_into: uuid.UUID | None,
    ) -> RowResult:
        """A person's decision on a reviewed row, through the module's services.

        `merge_into` must be a record the person may edit, inside the source's scope (B3).
        """
        ...

    async def visible(
        self, session: AsyncSession, actor: ImportActor, record_ids: Sequence[uuid.UUID | None]
    ) -> Sequence[bool]:
        """For a reader below scope `all` (B3): which rows' records they may see."""
        ...

    async def review_for(
        self,
        session: AsyncSession,
        actor: ImportActor,
        reviews: Sequence[Mapping[str, Any] | None],
    ) -> Sequence[Mapping[str, Any] | None]:
        """Each review payload as this reader may see it (ADR-047 field access).

        A field hidden from the reader is dropped and a masked one masked, as the target's own
        record API would show it; called on every read of a run's rows (lane A's #988 review).
        """
        ...

    def mentions(self, review: Mapping[str, Any], person_id: uuid.UUID) -> bool:
        """Whether a kept review payload is about this person (B6 erasure as a subject).

        The row-level hook (lane B's #988 review): a row in review may name a person before
        any record is made, so `record_id` alone can't find it. Pure, no I/O; a target whose
        payloads never name a person returns False.

        Match on person IDs in the payload only, never on names or e-mail text (lane B): a text
        match blanks other people who share a name and misses anyone written differently. A
        target whose payload would hold only text about a person keeps their ID in it for this.
        """
        ...

    async def concerns(self, session: AsyncSession, person_id: uuid.UUID) -> Sequence[uuid.UUID]:
        """Runs whose rows created or updated a record about this person.

        For B6 erasure as a subject; a target whose records name no person returns ().
        """
        ...


class TargetRegistrationError(Exception):
    """A target registered twice, or looked up but never registered (a programming error)."""


_TARGETS: dict[str, Target] = {}


def register_target(target: Target) -> None:
    """Make a module's target available (idempotent for the same object; at import time)."""
    known = _TARGETS.get(target.code)
    if known is not None and known is not target:
        msg = f"import target {target.code!r} is registered twice"
        raise TargetRegistrationError(msg)
    _TARGETS[target.code] = target


def unregister_target(code: str) -> None:
    """Tests only: forget a target."""
    _TARGETS.pop(code, None)


def target(code: str) -> Target | None:
    """The target with this code, or None (an unknown code is refused like not-found)."""
    return _TARGETS.get(code)


def targets() -> Sequence[Target]:
    """Every registered target, by code."""
    return [_TARGETS[code] for code in sorted(_TARGETS)]


__all__ = [
    "ImportActor",
    "Problem",
    "RowInput",
    "RowResult",
    "RunContext",
    "Target",
    "TargetRegistrationError",
    "register_target",
    "target",
    "targets",
    "unregister_target",
]
