"""Assets' targets on the shared import core (ADR-061 §9: target-first, lane A 2026-12-16).

Three targets, `assets.asset`, `assets.consumable` and `assets.vendor`, over the SAME row path
the `/assets/imports` job runs: `apply_rows` (lookups, checks, tag blocks, the asset limit,
deferred writes) in service/imports.py. Nothing of a row's rules is copied here (lane A's
condition 1); this file only translates between the core's rows and that path.

While both paths exist (until S2 retires the old loop), each writes through the assets
services with their version checks, so a run on each never overwrites the other unseen; the
two share no lock (lane A's condition 4).

A run acts as its actor: a person with their own rights, or a discovery source's service
identity (ADR-059, WP-065 I3) with the roles an admin gave it. Either way the actor's compiled
subject is checked for the import right (`require_import`), and every write goes through the
same services with that subject, so a source changes only what its identity's roles allow.

Not yet (each named in ADR-061's slices):
- custom fields: the core's `fields()` holds the fixed fields only (S2's screen adds the
  tenant's custom fields);
- a duplicate key in one file: the core refuses the later row (`duplicate_in_file`, §4), where
  the old job applied it after the first row.
"""

import time
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import PermissionDenied
from app.modules import procurement
from app.modules.assets.domain.batch import (
    COLUMNS,
    MATCHES,
    ImportKind,
    ImportMatch,
    ImportMode,
    ImportRowOutcome,
    required_fields,
)
from app.modules.assets.service.assets import MANAGE
from app.modules.assets.service.imports import (
    BATCH_SECONDS,
    Lookups,
    RowProblem,
    RowRules,
    Tally,
    apply_rows,
    require_import,
)
from app.modules.identity_access import Subject, subject_for
from app.shared.imports.domain import (
    NOT_MAPPED,
    FieldSpec,
    ImportDecision,
    ImportOutcome,
    Limits,
)
from app.shared.imports.ports import (
    ImportActor,
    Problem,
    RowInput,
    RowResult,
    RunContext,
    register_target,
)

FEATURE = "assets"
PERSON_NEEDED = "import_person_needed"  # errors.field.import_person_needed
_OUTCOMES = {ImportRowOutcome.CREATED: ImportOutcome.CREATED}


@dataclass(slots=True)
class Prepared:
    """One run's own lookups and its importer (never shared with another run)."""

    subject: Subject | None
    lookups: Lookups | None
    refused: Problem | None = None  # every row's problem (no person, or no right for the mode)


def _failed(rows: Sequence[RowInput], problem: Problem) -> list[RowResult]:
    return [RowResult(r.number, ImportOutcome.FAILED, problems=(problem,)) for r in rows]


class AssetsTarget:
    """One kind of the asset import (assets, consumables or vendors) as a core target."""

    def __init__(self, kind: ImportKind, permission: str) -> None:
        self.feature = FEATURE
        self.limits = Limits()
        self.kind = kind
        self.code = f"assets.{kind.value.removesuffix('s')}"
        self.permission = permission

    def fields(self) -> Sequence[FieldSpec]:
        """The fixed fields, in the old import's order; the match keys its MATCHES allow."""
        words: dict[str, set[str]] = {}
        for heading, key in COLUMNS[self.kind].items():
            words.setdefault(key, set()).add(heading)
        matches = [m.value for m in MATCHES[self.kind]]
        # The match fields first, in MATCHES' order: a run with no key asked for takes the
        # first (domain.default_match_key), the same one `_match` falls back to.
        order = [*[k for k in matches if k in words], *[k for k in words if k not in matches]]
        return [
            FieldSpec(
                key,
                f"asset_import_column.{key}",
                match_key=key in matches,
                words=frozenset(words[key]),
            )
            for key in order
        ]

    def _match(self, context: RunContext) -> ImportMatch:
        allowed = MATCHES[self.kind]
        if context.match_key is not None and context.match_key in {m.value for m in allowed}:
            return ImportMatch(context.match_key)
        return allowed[0]

    async def prepare(
        self, session: AsyncSession, actor: ImportActor, context: RunContext
    ) -> Prepared:
        """The importer and the run's own lookups; refused rows when the run can't apply."""
        subject = await self._importer(session, actor, context)
        if isinstance(subject, Problem):
            return Prepared(None, None, subject)
        return Prepared(subject, Lookups(tenant=actor.tenant_id, requester=actor.actor_id))

    async def _importer(
        self, session: AsyncSession, actor: ImportActor, context: RunContext
    ) -> Subject | Problem:
        """The actor's subject as it stands now, or the problem every row then has.

        A person, or a source's identity (a user row of type service): its subject is compiled
        from the roles given to it now, and one switched off gets the subject that may do
        nothing. Compiled again for every batch (lane B's I3 review, 4): a role taken away
        mid-run stops the next batch, not the next run.
        """
        subject = await subject_for(session, actor.tenant_id, actor.actor_id)
        try:
            require_import(subject, self.kind, ImportMode(context.mode.value))
        except PermissionDenied as refused:
            return Problem("row", refused.instance_code)
        return subject

    async def check(
        self,
        session: AsyncSession,
        actor: ImportActor,
        context: RunContext,
        prepared: Prepared,
        rows: Sequence[RowInput],
    ) -> Sequence[RowResult]:
        """A dry run is `apply` in a savepoint the core rolls back (the old job's AC2 too)."""
        return await self.apply(session, actor, context, prepared, rows)

    async def apply(
        self,
        session: AsyncSession,
        actor: ImportActor,
        context: RunContext,
        prepared: Prepared,
        rows: Sequence[RowInput],
    ) -> Sequence[RowResult]:
        """The rows through `apply_rows`, the old job's own path; those left over go next batch."""
        if prepared.refused is not None or prepared.subject is None or prepared.lookups is None:
            return _failed(rows, prepared.refused or Problem("row", PERSON_NEEDED))
        subject = await self._importer(session, actor, context)
        if isinstance(subject, Problem):
            return _failed(rows, subject)
        lookups = prepared.lookups
        mode, match = ImportMode(context.mode.value), self._match(context)
        needed = required_fields(self.kind, match, mode)
        results: dict[int, RowResult] = {}
        batch: list[tuple[int, dict[str, str]]] = []
        for row in rows:
            missing = [key for key in needed if key not in row.values]
            if missing:  # the old job refuses such a file at its mapping check
                problem = Problem(missing[0], NOT_MAPPED)
                results[row.number] = RowResult(
                    row.number, ImportOutcome.FAILED, problems=(problem,)
                )
            else:
                batch.append((row.number, dict(row.values)))
        if batch:
            how = RowRules(
                subject=subject,
                kind=self.kind,
                mode=mode,
                match_on=match,
                dry_run=context.dry_run,
                lookups=lookups,
                deadline=time.monotonic() + BATCH_SECONDS,
            )
            tally = Tally(problems=[])
            used = await apply_rows(session, how, batch, tally)
            for number, outcome in tally.rows:
                results[number] = _result(number, outcome)
            # Rows past the time bound are left to the core's next batch, unread.
            for number, _ in batch[used:]:
                results.pop(number, None)
        return [results[r.number] for r in rows if r.number in results]

    async def resolve(  # noqa: PLR0913 - the port's signature
        self,
        session: AsyncSession,
        actor: ImportActor,
        context: RunContext,
        row: RowInput,
        *,
        decision: ImportDecision,
        merge_into: uuid.UUID | None,
    ) -> RowResult:
        """Unreachable: no assets row is ever held for review.

        Each row matches by key or fails, so the core's decide() never gets here; a call is
        refused all the same.
        """
        del session, actor, context, decision, merge_into
        return RowResult(
            row.number, ImportOutcome.FAILED, problems=(Problem("row", "invalid_value"),)
        )

    async def visible(
        self, session: AsyncSession, actor: ImportActor, record_ids: Sequence[uuid.UUID | None]
    ) -> Sequence[bool]:
        """Kept rows hold no record (failed rows only): nothing more to hide."""
        del session, actor
        return [True for _ in record_ids]

    async def review_for(
        self,
        session: AsyncSession,
        actor: ImportActor,
        reviews: Sequence[Mapping[str, Any] | None],
    ) -> Sequence[Mapping[str, Any] | None]:
        """No assets row is held for review, so there is no payload to narrow."""
        del session, actor
        return list(reviews)

    def mentions(self, review: Mapping[str, Any], person_id: uuid.UUID) -> bool:
        """No assets row is held for review, so no payload names anyone."""
        del review, person_id
        return False

    async def concerns(self, session: AsyncSession, person_id: uuid.UUID) -> Sequence[uuid.UUID]:
        """No run is about a person: the asset import names none.

        It has no owner or user column, and a vendor's contact is free text, not a person.
        """
        del session, person_id
        return ()


def _result(number: int, outcome: ImportRowOutcome | RowProblem) -> RowResult:
    if isinstance(outcome, RowProblem):
        problem = Problem(outcome.field, outcome.code)
        return RowResult(number, ImportOutcome.FAILED, problems=(problem,))
    return RowResult(number, _OUTCOMES.get(outcome, ImportOutcome.UPDATED))


TARGETS = (
    AssetsTarget(ImportKind.ASSETS, MANAGE),
    AssetsTarget(ImportKind.CONSUMABLES, MANAGE),
    # Vendors: creating is the commonest right; the mode's own rights are checked per run.
    AssetsTarget(ImportKind.VENDORS, procurement.VENDORS_CREATE),
)


def register() -> None:
    """Make the assets targets available on the import core (at module import)."""
    for found in TARGETS:
        register_target(found)


__all__ = ["TARGETS", "AssetsTarget", "register"]
