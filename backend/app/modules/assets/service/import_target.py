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

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import FieldError, NotFound, PermissionDenied, ValidationFailed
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
from app.modules.assets.infra.models import Asset
from app.modules.assets.service.assets import (
    MANAGE,
    MONEY_FIELDS,
    VIEW,
    VIEW_FINANCIALS,
    asset_scope,
)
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
# D-246: a row matched by serial that a person must decide, with the reason in words.
# The assets a reason names travel in the review payload's candidates (with their role), never
# in the problem's params: `review_for` blanks those a reader may not view (lane B's #1089 read).
REVIEW_CONFLICT = "import_review_serial_name_conflict"
REVIEW_NO_SERIAL = "import_review_no_serial"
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
        by_serial = self.kind is ImportKind.ASSETS and match is ImportMatch.SERIAL_NUMBER
        for row in rows:
            missing = [key for key in needed if key not in row.values]
            if by_serial and missing == ["serial_number"]:
                # The column is mapped but this row's cell is empty (the core leaves empty cells
                # out): no serial reported, a person's call (D-246), not a mapping error.
                results[row.number] = _review(
                    row.number,
                    dict(row.values),
                    Problem("serial_number", REVIEW_NO_SERIAL),
                    [],
                )
            elif missing:  # the old job refuses such a file at its mapping check
                problem = Problem(missing[0], NOT_MAPPED)
                results[row.number] = RowResult(
                    row.number, ImportOutcome.FAILED, problems=(problem,)
                )
            else:
                batch.append((row.number, dict(row.values)))
        if batch and by_serial:
            held = await _reviews(session, batch)
            results.update(held)
            batch = [(number, values) for number, values in batch if number not in held]
        if batch:
            results.update(
                await self._apply_batch(
                    session, actor, context, subject=subject, lookups=lookups, batch=batch
                )
            )
        return [results[r.number] for r in rows if r.number in results]

    async def _apply_batch(  # noqa: PLR0913 - the run's parts, explicit
        self,
        session: AsyncSession,
        actor: ImportActor,
        context: RunContext,
        *,
        subject: Subject,
        lookups: Lookups,
        batch: list[tuple[int, dict[str, str]]],
    ) -> dict[int, RowResult]:
        """The rows the asset rules apply now; those past the time bound go next batch."""
        mode, match = ImportMode(context.mode.value), self._match(context)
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
        if not context.dry_run and context.source_kind != UPLOAD:
            await _mark_discovered(session, actor.tenant_id, batch[:used])
        # Rows past the time bound are left to the core's next batch, unread.
        later = {number for number, _ in batch[used:]}
        return {
            number: _result(number, outcome)
            for number, outcome in tally.rows
            if number not in later
        }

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
        """A person's decision on a row held for review (D-246), through the same row path.

        Accept makes a new asset from the row (the server numbers its tag); merge applies the
        row to the asset the person chose, by its tag, with their own rights and its version
        check. Anything refused raises a labelled problem, so the core leaves the row open
        instead of recording a decision that changed nothing.
        """
        if self.kind is not ImportKind.ASSETS:
            raise ValidationFailed(errors=[_field_error("row", "invalid_value")])
        subject = await self._importer(session, actor, context)
        if isinstance(subject, Problem):
            raise PermissionDenied(code=subject.code)
        values = {k: v for k, v in row.values.items() if k != "tag"}
        if decision is ImportDecision.MERGE:
            chosen = await session.scalar(
                select(Asset).where(Asset.id == merge_into, Asset.deleted_at.is_(None))
            )
            if chosen is None or not chosen.tag:
                raise NotFound(code="asset_not_found")
            values["tag"] = chosen.tag
            mode = ImportMode.UPDATE
        else:
            mode = ImportMode.ADD
        if not (values.get("serial_number") or "").strip():
            values.pop("serial_number", None)  # no serial reported: none is set
        how = RowRules(
            subject=subject,
            kind=self.kind,
            mode=mode,
            match_on=ImportMatch.TAG,
            dry_run=False,
            lookups=Lookups(tenant=actor.tenant_id, requester=actor.actor_id),
            deadline=time.monotonic() + BATCH_SECONDS,
        )
        # The newest asset this person had made before, so the one made now is found exactly
        # (lane B's #1089 note: never a same-name asset that just appeared elsewhere).
        before = await session.scalar(  # PostgreSQL has no max(uuid): the newest by order
            select(Asset.id)
            .where(Asset.created_by == actor.actor_id)
            .order_by(Asset.id.desc())
            .limit(1)
        )
        tally = Tally(problems=[])
        await apply_rows(session, how, [(row.number, values)], tally)
        outcome = dict(tally.rows).get(row.number)
        if outcome is None or isinstance(outcome, RowProblem):
            field, code = (
                ("row", "invalid_value") if outcome is None else (outcome.field, outcome.code)
            )
            raise ValidationFailed(errors=[_field_error(field, code)])
        result = _result(row.number, outcome)
        if decision is ImportDecision.MERGE:
            return RowResult(row.number, result.outcome, record_id=merge_into)
        # The row path reports outcomes, not ids: the asset this person just made, in this
        # transaction, under the row's name (ids are UUIDv7, so the newest is the last made).
        found = select(Asset.id).where(
            Asset.created_by == actor.actor_id,
            Asset.name == values.get("name"),
            Asset.deleted_at.is_(None),
        )
        if before is not None:
            found = found.where(Asset.id > before)
        if values.get("serial_number"):
            found = found.where(Asset.serial_number == values["serial_number"])
        made = await session.scalar(found.order_by(Asset.id.desc()).limit(1))
        return RowResult(row.number, result.outcome, record_id=made)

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
        """The candidates as this reader may see them (lane B's #1089 read, 2).

        Read now, not when the row was held: who may see which asset changes, and assets narrow
        per record. One the reader may not view keeps its role but loses its id and tag (the
        screen says "an asset you can't view").

        BID-047 (the coordinator, 29 Dec): the row's own values follow the asset record's field
        rules too. Money (the price, tax, unit cost, depreciation settings) is dropped for a
        reader without `assets.view_financials`, here on the server, and `hidden` names what
        was dropped so the screen can say so.
        """
        subject = await subject_for(session, actor.tenant_id, actor.actor_id)
        if not subject.holds(VIEW_FINANCIALS):
            reviews = [_without_money(review) for review in reviews]
        ids = {
            uuid.UUID(str(c["id"]))
            for review in reviews
            if review is not None
            for c in review.get("candidates") or []
            if c.get("id")
        }
        if not ids:
            return list(reviews)
        seen: set[uuid.UUID] = set()
        if subject.holds(VIEW):
            seen = set(
                await session.scalars(
                    select(Asset.id).where(
                        Asset.id.in_(ids), Asset.deleted_at.is_(None), asset_scope(subject)
                    )
                )
            )
        shown: list[Mapping[str, Any] | None] = []
        for review in reviews:
            if review is None:
                shown.append(None)
                continue
            candidates = [
                c
                if c.get("id") and uuid.UUID(str(c["id"])) in seen
                else {"role": c.get("role"), "id": None, "tag": None, "hidden": True}
                for c in review.get("candidates") or []
            ]
            shown.append({**review, "candidates": candidates})
        return shown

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


def _field_error(field: str, code: str) -> FieldError:
    return FieldError(field=f"values.{field}", code=code, message_key=f"errors.field.{code}")


async def _reviews(
    session: AsyncSession, batch: Sequence[tuple[int, Mapping[str, str]]]
) -> dict[int, RowResult]:
    """The rows matched by serial that a person must decide (D-246); nothing is written.

    No serial reported: there is nothing to match by. A serial that is one asset's while the
    row's name is another's (exactly one other): which one it is, is a person's call. Each says
    why with its problem code (labels, never the cell's text) and keeps the row's values and the
    assets it names for the reviewer.
    """

    def norm(value: str | None) -> str:
        return (value or "").strip().casefold()

    serials = {norm(v.get("serial_number")) for _, v in batch} - {""}
    names = {norm(v.get("name")) for _, v in batch} - {""}
    found = (
        await session.execute(
            select(Asset.id, Asset.tag, Asset.serial_number, Asset.name).where(
                Asset.deleted_at.is_(None),
                or_(
                    func.lower(func.btrim(Asset.serial_number)).in_(serials),
                    func.lower(func.btrim(Asset.name)).in_(names),
                ),
            )
        )
    ).all()
    by_serial = {norm(r.serial_number): r for r in found if r.serial_number}
    by_name: dict[str, list[Any]] = {}
    for r in found:
        by_name.setdefault(norm(r.name), []).append(r)
    held: dict[int, RowResult] = {}
    for number, values in batch:
        serial = norm(values.get("serial_number"))
        named = by_name.get(norm(values.get("name")), [])
        if not serial:
            held[number] = _review(
                number,
                values,
                Problem("serial_number", REVIEW_NO_SERIAL),
                [("name", r) for r in named],
            )
            continue
        owner = by_serial.get(serial)
        others = [r for r in named if owner is not None and r.id != owner.id]
        if owner is not None and len(others) == 1 and len(named) == 1:
            other = others[0]
            reason = Problem("serial_number", REVIEW_CONFLICT)
            held[number] = _review(number, values, reason, [("serial", owner), ("name", other)])
    return held


def _review(
    number: int,
    values: Mapping[str, str],
    reason: Problem,
    candidates: Sequence[tuple[str, Any]],
) -> RowResult:
    """A held row: why (a code), its values, and the assets it names with their role.

    Role "serial": the asset holding the row's serial; "name": the one holding its name. Merge
    copies the row's serial too, so a conflict row can be linked only to its serial's asset.
    """
    return RowResult(
        number,
        ImportOutcome.NEEDS_REVIEW,
        problems=(reason,),
        review={
            "values": dict(values),
            "candidates": [
                {"role": role, "id": str(c.id), "tag": c.tag} for role, c in candidates[:5]
            ],
        },
    )


UPLOAD = "upload"  # a file a person uploaded; every other source kind is a discovery source


async def _mark_discovered(
    session: AsyncSession, tenant_id: uuid.UUID, batch: Sequence[tuple[int, Mapping[str, str]]]
) -> None:
    """BID-047: the serials a discovery source reported become the assets' discovered serial.

    `discovered_serial` is "set by discovery only", and the "Recently discovered" view reads it:
    a scheduled file drop or REST pull is discovery, a person's upload is not. Only an asset that
    has none yet takes it (a later report never rewrites what was first discovered).
    """
    serials = {
        v["serial_number"].strip() for _, v in batch if (v.get("serial_number") or "").strip()
    }
    if not serials:
        return
    await session.execute(
        update(Asset)
        .where(
            Asset.tenant_id == tenant_id,
            Asset.serial_number.in_(serials),
            Asset.discovered_serial.is_(None),
            Asset.deleted_at.is_(None),
        )
        .values(discovered_serial=Asset.serial_number)
        .execution_options(synchronize_session=False)
    )


# What a held row may carry that is money (D-157): the record's own plus a consumable's cost.
_MONEY_VALUES = frozenset({*MONEY_FIELDS, "unit_cost"})


def _without_money(review: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    """A held row's payload with its money values dropped and named in `hidden`."""
    if review is None:
        return None
    values = dict(review.get("values") or {})
    hidden = sorted(k for k in values if k in _MONEY_VALUES)
    if not hidden:
        return review
    return {
        **review,
        "values": {k: v for k, v in values.items() if k not in _MONEY_VALUES},
        "hidden": hidden,
    }
