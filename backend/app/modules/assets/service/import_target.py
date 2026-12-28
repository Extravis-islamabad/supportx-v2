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

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import FieldError, NotFound, PermissionDenied, ValidationFailed
from app.modules import procurement
from app.modules.assets.domain import identity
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
from app.modules.assets.service.assets import MANAGE, VIEW, asset_scope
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
# BID-007: the row's serial is one asset's and its MAC another's: never re-linked silently.
REVIEW_MAC_CONFLICT = "import_review_serial_mac_conflict"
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
        unserialled: list[tuple[int, dict[str, str]]] = []
        for row in rows:
            missing = [key for key in needed if key not in row.values]
            # A blank serial cell reads as none reported, whether the reader left it out or kept
            # it empty (BID-007: either way the row may still match by its MAC).
            blank_serial = by_serial and not (row.values.get("serial_number") or "").strip()
            if blank_serial and missing in ([], ["serial_number"]):
                # The column is mapped but this row's cell is empty (the core leaves empty cells
                # out): no serial reported. BID-007: matched by its MAC when exactly one live
                # asset holds it, else a person's call (D-246), not a mapping error.
                unserialled.append((row.number, dict(row.values)))
            elif missing:  # the old job refuses such a file at its mapping check
                problem = Problem(missing[0], NOT_MAPPED)
                results[row.number] = RowResult(
                    row.number, ImportOutcome.FAILED, problems=(problem,)
                )
            else:
                batch.append((row.number, dict(row.values)))
        by_mac: list[tuple[int, dict[str, str]]] = []
        if unserialled:
            # Unmatched ones join the batch, so the review names their name's and MAC's assets.
            by_mac, unmatched = await _by_mac(session, unserialled)
            batch += unmatched
        if batch and by_serial:
            held = await _reviews(session, batch)
            results.update(held)
            batch = [(number, values) for number, values in batch if number not in held]
        if by_mac:
            # BID-007: each applied to the one asset holding its MAC, by that asset's tag, as a
            # reviewer's "link" applies a row (resolve): an update, never a new asset.
            mac_rules = RowRules(
                subject=subject,
                kind=self.kind,
                mode=ImportMode.UPDATE,
                match_on=ImportMatch.TAG,
                dry_run=context.dry_run,
                lookups=lookups,
                deadline=time.monotonic() + BATCH_SECONDS,
            )
            await _run(session, mac_rules, by_mac, results)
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
            await _run(session, how, batch, results)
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
        screen says "an asset you can't view"); the row's own values are the core's to guard
        (B3, B6).
        """
        ids = {
            uuid.UUID(str(c["id"]))
            for review in reviews
            if review is not None
            for c in review.get("candidates") or []
            if c.get("id")
        }
        if not ids:
            return list(reviews)
        subject = await subject_for(session, actor.tenant_id, actor.actor_id)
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


async def _run(
    session: AsyncSession,
    how: RowRules,
    batch: Sequence[tuple[int, dict[str, str]]],
    results: dict[int, RowResult],
) -> None:
    """The rows through `apply_rows`, their outcomes into `results`.

    Rows past the time bound are left to the core's next batch, unread.
    """
    tally = Tally(problems=[])
    used = await apply_rows(session, how, batch, tally)
    for number, outcome in tally.rows:
        results[number] = _result(number, outcome)
    for number, _ in batch[used:]:
        results.pop(number, None)


async def _by_mac(
    session: AsyncSession, rows: Sequence[tuple[int, dict[str, str]]]
) -> tuple[list[tuple[int, dict[str, str]]], list[tuple[int, dict[str, str]]]]:
    """BID-007: rows with no serial, matched by MAC when exactly one live asset holds it.

    Matched: the row, without a serial and with the holder's tag, to update that asset (the
    plan's order: serial, then MAC). The rest (no MAC, a MAC nobody holds, one several live
    assets hold, or a holder with no tag) go back as they came, for `_reviews` to hold as before
    (no serial reported, D-246), naming the assets that hold its name or MAC: never a silent
    re-link (the coordinator's condition).
    """

    def mac(value: str | None) -> str:
        return identity.mac_address(value)[0] or ""

    wanted = {mac(values.get("mac_address")) for _, values in rows} - {""}
    holders: dict[str, list[Any]] = {}
    if wanted:
        found = await session.execute(
            select(Asset.id, Asset.tag, Asset.mac_address).where(
                Asset.deleted_at.is_(None), Asset.mac_address.in_(wanted)
            )
        )
        for r in found:
            holders.setdefault(r.mac_address, []).append(r)
    matched: list[tuple[int, dict[str, str]]] = []
    unmatched: list[tuple[int, dict[str, str]]] = []
    for number, values in rows:
        owners = holders.get(mac(values.get("mac_address")), [])
        if len(owners) == 1 and owners[0].tag:
            row_values = {k: v for k, v in values.items() if k not in {"serial_number", "tag"}}
            matched.append((number, {**row_values, "tag": owners[0].tag}))
        else:
            unmatched.append((number, values))
    return matched, unmatched


async def _reviews(
    session: AsyncSession, batch: Sequence[tuple[int, Mapping[str, str]]]
) -> dict[int, RowResult]:
    """The rows matched by serial that a person must decide (D-246); nothing is written.

    No serial reported: there is nothing to match by. A serial that is one asset's while the
    row's name is another's (exactly one other): which one it is, is a person's call. BID-007: a
    serial that is one asset's while the row's MAC address is another live asset's is a
    person's call too, never an overwrite of either (the coordinator's condition). Each says why
    with its problem code (labels, never the cell's text) and keeps the row's values and the
    assets it names for the reviewer.
    """

    def norm(value: str | None) -> str:
        return (value or "").strip().casefold()

    def mac(value: str | None) -> str:
        return identity.mac_address(value)[0] or ""

    serials = {norm(v.get("serial_number")) for _, v in batch} - {""}
    names = {norm(v.get("name")) for _, v in batch} - {""}
    macs = {mac(v.get("mac_address")) for _, v in batch} - {""}
    found = (
        await session.execute(
            select(Asset.id, Asset.tag, Asset.serial_number, Asset.name, Asset.mac_address).where(
                Asset.deleted_at.is_(None),
                or_(
                    func.lower(func.btrim(Asset.serial_number)).in_(serials),
                    func.lower(func.btrim(Asset.name)).in_(names),
                    Asset.mac_address.in_(macs),
                ),
            )
        )
    ).all()
    by_serial = {norm(r.serial_number): r for r in found if r.serial_number}
    by_name: dict[str, list[Any]] = {}
    by_mac: dict[str, list[Any]] = {}
    for r in found:
        by_name.setdefault(norm(r.name), []).append(r)
        if r.mac_address:
            by_mac.setdefault(r.mac_address, []).append(r)
    held: dict[int, RowResult] = {}
    for number, values in batch:
        serial = norm(values.get("serial_number"))
        named = by_name.get(norm(values.get("name")), [])
        by_address = by_mac.get(mac(values.get("mac_address")), [])
        if not serial:
            held[number] = _review(
                number,
                values,
                Problem("serial_number", REVIEW_NO_SERIAL),
                [("name", r) for r in named] + [("mac", r) for r in by_address],
            )
            continue
        owner = by_serial.get(serial)
        elsewhere = [r for r in by_address if owner is not None and r.id != owner.id]
        if elsewhere:
            reason = Problem("mac_address", REVIEW_MAC_CONFLICT)
            candidates = [("serial", owner), *[("mac", r) for r in elsewhere]]
            held[number] = _review(number, values, reason, candidates)
            continue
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
