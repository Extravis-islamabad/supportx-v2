"""Merging duplicate assets (WP-049b S4b; REQ-AST-052).

- **Who:** `assets.manage` on BOTH assets, checked by the server within its scope: an asset the
  person may not manage is refused (403 when they see it, 404 otherwise). Assets at two sites
  need both sites managed (`asset_merge_site_not_managed`). A merge never crosses tenants: the
  other tenant's asset is simply not found (RLS).
- **Preview:** for each field in MERGE_FIELDS, both values and the suggested side (the
  survivor's value unless it has none). The suggested survivor is the discovered asset, then the
  newest scan (the spec's default); the person may swap them. Money is shown and chosen only
  with `assets.view_financials` (D-157); without it the survivor's money stays.
- **The merge, one transaction:** the survivor takes the chosen values through the ordinary
  update (every rule holds); work-item links move through lane A's `repoint_asset_links`
  (registered with the linked-records port); cost lines, notes, fitted components, static
  group memberships and relationships move too; the merged asset goes to the trash (soft
  delete) with a "merged into" history line, and keeps its tag, serial and barcode, copied
  into the merge as an alias: they find the survivor (list search, and the record's ID).
  The route writes ONE `asset.merged` audit entry with the field-by-field mapping.
- **Restore:** the merged asset can be restored from the trash, but only after a warning
  (`asset_restore_merged`, 409, then `confirm_merged`): the restore ends the alias and never
  moves anything back (assets.py `restore_asset`).
- **Loans and bookings (R1):** the merged asset's open loan and its live bookings (booked, not
  yet ended) move to the survivor in the same transaction, each with a history line and its
  moved event (`assets.loan.moved`, `assets.booking.moved`); the borrower then holds the
  survivor (a survivor already held by someone else refuses: `asset_merge_survivor_held`), the
  duplicate's holder is cleared (no automatic state move) and its pending acknowledgements are
  withdrawn. Refused, with nothing changed, when the survivor is lent too
  (`asset_merge_both_on_loan`), or when a moving loan or booking would share a moment with one
  of the survivor's bookings (`asset_merge_booking_clash`) or its open loan
  (`asset_merge_loan_clash`): never a silent double booking. Returned loans and lapsed,
  cancelled or handed-over bookings stay with the merged asset as its history.
- An asset fitted to the other one is not merged (`asset_merge_nested`).
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, PermissionDenied
from app.core.logging import get_logger
from app.modules.assets.domain.batch import (
    MERGE_FIELDS,
    MERGE_SURVIVOR_HELD,
    MONEY_CHOICES,
    Hold,
    HoldKind,
    MergeCandidate,
    MergeSide,
    default_side,
    merge_choice_problems,
    merge_hold_refusal,
    moving_counts,
    suggest_survivor,
    survivor_held_by_another,
)
from app.modules.assets.domain.catalogue import AssetStateCategory
from app.modules.assets.domain.loans import Period
from app.modules.assets.events import AssetBookingMoved, AssetLoanMoved
from app.modules.assets.infra.models import (
    Asset,
    AssetAcknowledgement,
    AssetBooking,
    AssetCost,
    AssetGroup,
    AssetGroupMember,
    AssetLoan,
    AssetLoanItem,
    AssetMerge,
    AssetNote,
    AssetRelationship,
    AssetState,
)
from app.modules.assets.service import valuations
from app.modules.assets.service.acknowledgements import announce_changed as acknowledgement_changed
from app.modules.assets.service.assets import (
    DELETE,
    MANAGE,
    RECORD_TYPE,
    _json,
    _refuse,
    _require,
    _saved,
    _tenant,
    _visible,
    sees_money,
    update_asset,
)
from app.modules.assets.service.linked import linked_port
from app.modules.assets.service.moves import move_asset
from app.modules.assets.service.ownership import Holder, holder_of, set_holder
from app.modules.identity_access import Subject
from app.shared.clock import system_clock
from app.shared.events import record_event
from app.shared.history import Change, Source, record_changes
from app.shared.history.conflicts import stale_version
from app.shared.ids import new_id

log = get_logger(__name__)

MERGED_INTO = "merged_into"  # the merged asset's history line
MERGED_FROM = "merged_from"  # the survivor's
SITE_NOT_MANAGED = "asset_merge_site_not_managed"
MOVED_BY_MERGE = "asset_merged"  # a moved loan's or booking's history line: merged -> survivor
LOAN_RECORD = "asset_loan"
BOOKING_RECORD = "asset_booking"


def label(row: Asset) -> str:
    """How a history line names an asset: its tag, else its name."""
    return row.tag or row.name


@dataclass(frozen=True, slots=True)
class MergeField:
    """One field of the preview: both values, the suggested side; money hidden without the right."""

    field: str
    survivor: Any
    merged: Any
    side: MergeSide
    hidden: bool = False


@dataclass(frozen=True, slots=True)
class MergePreview:
    """The two assets in the suggested order, and the field-by-field choice."""

    survivor: Asset
    merged: Asset
    fields: list[MergeField]
    swapped: bool  # the suggestion reversed the order asked for
    moving: dict[str, int] = field(default_factory=dict)  # open loans and bookings that move
    refusal: tuple[str, dict[str, str]] | None = None  # why the merge would be refused


@dataclass(slots=True)
class MergeResult:
    """The survivor after the merge, the merge row, and what moved (counts)."""

    survivor: Asset
    merge: AssetMerge
    mapping: list[dict[str, str]]
    moved: dict[str, int] = field(default_factory=dict)


async def _manageable(
    session: AsyncSession, subject: Subject, first_id: uuid.UUID, second_id: uuid.UUID
) -> tuple[Asset, Asset]:
    """Both assets, locked, each managed by the subject; refused otherwise (never a hint)."""
    _require(subject, MANAGE)
    if first_id == second_id:
        raise Conflict(code="asset_merge_same")
    first = await _visible(session, subject, first_id, permission=MANAGE)
    try:
        second = await _visible(session, subject, second_id, permission=MANAGE)
    except PermissionDenied:
        # Seen but not managed: at another site the person does not manage, say so plainly.
        seen = await session.scalar(select(Asset.site_id).where(Asset.id == second_id))
        if seen != first.site_id:
            raise PermissionDenied(code=SITE_NOT_MANAGED, params={"permission": MANAGE}) from None
        raise
    return first, second


def _candidate(row: Asset) -> MergeCandidate:
    return MergeCandidate(
        discovered=row.discovered_serial is not None, last_scanned_at=row.last_scanned_at
    )


def _fields(survivor: Asset, merged: Asset, *, money: bool) -> list[MergeField]:
    found: list[MergeField] = []
    for name in MERGE_FIELDS:
        mine, theirs = getattr(survivor, name), getattr(merged, name)
        if name in MONEY_CHOICES and not money:
            found.append(MergeField(name, None, None, MergeSide.SURVIVOR, hidden=True))
            continue
        found.append(MergeField(name, _json(mine), _json(theirs), default_side(mine, theirs)))
    return found


async def _may_trash(session: AsyncSession, subject: Subject, merged: Asset) -> None:
    """A merge trashes the merged asset, so it needs assets.delete on that one too (D-185).

    Lane C's #623 review: assets.manage alone (vendor support's, at "view and change") never
    trashes.
    """
    _require(subject, DELETE)
    await _visible(session, subject, merged.id, permission=DELETE)


async def preview(
    session: AsyncSession, subject: Subject, first_id: uuid.UUID, second_id: uuid.UUID
) -> MergePreview:
    """What a merge of the two would keep, with the suggested survivor first."""
    first, second = await _manageable(session, subject, first_id, second_id)
    swapped = suggest_survivor(_candidate(first), _candidate(second)) == 1
    survivor, merged = (second, first) if swapped else (first, second)
    await _may_trash(session, subject, merged)
    found = await holds(session, survivor, merged)
    return MergePreview(
        survivor=survivor,
        merged=merged,
        fields=_fields(survivor, merged, money=sees_money(subject)),
        swapped=swapped,
        moving=found.counts,
        refusal=refusal(found, survivor, merged),
    )


async def _blockers(survivor: Asset, merged: Asset) -> None:
    if survivor.id == merged.parent_asset_id or merged.id == survivor.parent_asset_id:
        raise Conflict(code="asset_merge_nested")


# --- the merged asset's open loan and bookings (R1, lane B) -------------------------------------


@dataclass(slots=True)
class MergeHolds:
    """What holds each asset now: the merged asset's moves, the survivor's stay.

    `loans` are the merged asset's unreturned loan items with their loans; `bookings` its live
    bookings (booked, not yet ended). Lapsed, cancelled and handed-over bookings and returned
    loans stay with the merged asset as its history (its ID opens the survivor).
    """

    loans: list[tuple[AssetLoanItem, AssetLoan]]
    bookings: list[AssetBooking]
    moving: list[Hold]
    survivor: list[Hold]
    survivor_loans: dict[uuid.UUID, AssetLoan]

    @property
    def counts(self) -> dict[str, int]:
        """How many open loans and bookings move."""
        return moving_counts(self.moving)


def _loan_holder(loan: AssetLoan) -> Holder:
    """Who a loan gives its assets to: the department lent to, else the borrower."""
    if loan.department_id is not None:
        return Holder("department", loan.department_id)
    return Holder("user", loan.borrower_id)


def _loan_period(loan: AssetLoan, now: datetime) -> Period:
    # As a new booking sees it (bookings.held_periods): due, or now while overdue.
    return Period(loan.starts_at, max(loan.due_at, now))


async def _open_loans(
    session: AsyncSession, asset_id: uuid.UUID
) -> list[tuple[AssetLoanItem, AssetLoan]]:
    rows = await session.execute(
        select(AssetLoanItem, AssetLoan)
        .join(AssetLoan, AssetLoan.id == AssetLoanItem.loan_id)
        .where(
            AssetLoanItem.asset_id == asset_id,
            AssetLoanItem.returned_at.is_(None),
            AssetLoanItem.deleted_at.is_(None),
        )
        .with_for_update(of=AssetLoanItem)
    )
    return [(item, loan) for item, loan in rows.tuples()]


async def _live_bookings(
    session: AsyncSession, asset_id: uuid.UUID, now: datetime
) -> list[AssetBooking]:
    return list(
        await session.scalars(
            select(AssetBooking)
            .where(
                AssetBooking.asset_id == asset_id,
                AssetBooking.status == "booked",
                AssetBooking.deleted_at.is_(None),
                AssetBooking.ends_at > now,
            )
            .order_by(AssetBooking.starts_at, AssetBooking.id)
            .with_for_update()
        )
    )


async def holds(session: AsyncSession, survivor: Asset, merged: Asset) -> MergeHolds:
    """Both assets' holds (both asset rows are locked by the caller, as a booking locks one)."""
    now = system_clock.now()
    loans = await _open_loans(session, merged.id)
    bookings = await _live_bookings(session, merged.id, now)
    kept_loans = await _open_loans(session, survivor.id)
    kept_bookings = await _live_bookings(session, survivor.id, now)
    return MergeHolds(
        loans=loans,
        bookings=bookings,
        moving=[Hold(HoldKind.LOAN, loan.id, _loan_period(loan, now)) for _, loan in loans]
        + [Hold(HoldKind.BOOKING, b.id, Period(b.starts_at, b.ends_at)) for b in bookings],
        survivor=[Hold(HoldKind.LOAN, loan.id, _loan_period(loan, now)) for _, loan in kept_loans]
        + [Hold(HoldKind.BOOKING, b.id, Period(b.starts_at, b.ends_at)) for b in kept_bookings],
        survivor_loans={loan.id: loan for _, loan in kept_loans},
    )


def refusal(found: MergeHolds, survivor: Asset, merged: Asset) -> tuple[str, dict[str, str]] | None:
    """The labelled refusal (code and params) when the holds cannot all move, else None.

    The params name what is in the way, so the person resolves it first: the survivor's booking
    (its period) or loan (its display ID and due date), or that someone else holds the survivor.
    """
    found_refusal = merge_hold_refusal(found.moving, found.survivor)
    if found_refusal is None:
        # The survivor held by someone other than the moving loan's borrower: never taken
        # from them silently (lane A's review).
        kept = holder_of(survivor)
        borrower = None if not found.loans else _loan_holder(found.loans[0][1])
        if kept is not None and survivor_held_by_another(
            (kept.kind, kept.id), None if borrower is None else (borrower.kind, borrower.id)
        ):
            return MERGE_SURVIVOR_HELD, {"asset": label(survivor), "holder_kind": kept.kind}
        return None
    held = found_refusal.held
    params = {
        "asset": label(survivor),
        "merged": label(merged),
        "starts_at": held.period.starts_at.isoformat(),
        "ends_at": held.period.due_at.isoformat(),
    }
    if held.kind == HoldKind.LOAN:
        loan = found.survivor_loans[held.id]
        params["loan"] = loan.display_id or ""
        params["ends_at"] = loan.due_at.isoformat()
    else:
        params["booking_id"] = str(held.id)
    return found_refusal.code, params


async def _lent_out(
    session: AsyncSession, subject: Subject, survivor: Asset, source: Source
) -> Asset:
    """The survivor goes in use, as a new loan puts it (unless it already is).

    So the loan's return later moves it back to stock along its life cycle, as for any loan.
    """
    state = await session.get(AssetState, survivor.state_id)
    if state is not None and state.category == AssetStateCategory.IN_USE:
        return survivor
    in_use = await session.scalar(
        select(AssetState).where(
            AssetState.category == AssetStateCategory.IN_USE,
            AssetState.is_default_for_category,
            AssetState.deleted_at.is_(None),
        )
    )
    if in_use is None:  # seeded with the catalogue, as for a new loan (loans._default_state)
        raise Conflict(code="asset_no_default_state", params={"category": "in_use"})
    return await move_asset(
        session, subject, survivor.id, to_state_id=in_use.id, reason=None,
        expected_version=survivor.version, source=source,
    )  # fmt: skip


async def _withdraw_acknowledgements(
    session: AsyncSession, subject: Subject, merged: Asset
) -> None:
    """The duplicate's pending acknowledgements are no longer asked (as a closed audit's are).

    Soft-deleted, so they leave "My assets", with their changed event; accepted or disputed ones
    stay as history.
    """
    pending = list(
        await session.scalars(
            select(AssetAcknowledgement).where(
                AssetAcknowledgement.asset_id == merged.id,
                AssetAcknowledgement.status == "pending",
                AssetAcknowledgement.deleted_at.is_(None),
            )
        )
    )
    for ack in pending:
        ack.deleted_at = system_clock.now()
        ack.updated_by = subject.user_id
        ack.version += 1
        await session.flush()
        await acknowledgement_changed(session, ack)


async def _move_holds(  # noqa: PLR0913 - the holds, both assets, who, the merge, the source
    session: AsyncSession,
    subject: Subject,
    found: MergeHolds,
    survivor: Asset,
    merged: Asset,
    *,
    merge_id: uuid.UUID,
    source: Source,
) -> Asset:
    """The open loan and live bookings now hold the survivor; its holder is the borrower.

    Each moved row gets a history line (`asset_merged`: the merged asset's label to the
    survivor's) and its own moved event, so the loan and booking screens and the borrower's own
    lists refresh live. The survivor goes in use and the borrower (or the department lent to)
    holds it, as a new loan does, so it shows in their "my assets" with its due date; the
    duplicate's holder is cleared, as a return clears it, without the automatic state move.
    """
    moved = [Change(MOVED_BY_MERGE, label(merged), label(survivor))]
    for item, loan in found.loans:
        item.asset_id = survivor.id
        item.version += 1
        item.updated_by = subject.user_id
        loan.version += 1
        loan.updated_by = subject.user_id
        await session.flush()
        await record_changes(
            session, record_type=LOAN_RECORD, record_id=loan.id, version=loan.version,
            kind="updated", changes=moved, source=source,
        )  # fmt: skip
        await record_event(
            session,
            AssetLoanMoved(
                loan_id=loan.id, borrower_id=loan.borrower_id, from_asset_id=merged.id,
                to_asset_id=survivor.id, merge_id=merge_id, department_id=loan.department_id,
                site_id=loan.site_id,
            ),
            aggregate_id=loan.id,
            aggregate_version=loan.version,
        )  # fmt: skip
        survivor = await _lent_out(session, subject, survivor, source)
        # Already held by the same borrower (checked in `refusal`): no change, no new question.
        # Otherwise its new holding asks for an acknowledgement if its type does (ask_if_needed).
        # The history's reason names the other asset of the merge.
        survivor = await set_holder(
            session, subject, survivor.id, _loan_holder(loan),
            expected_version=survivor.version, source=source, reason=label(merged),
        )  # fmt: skip
    for booking in found.bookings:
        booking.asset_id = survivor.id
        booking.version += 1
        booking.updated_by = subject.user_id
        await session.flush()
        await record_changes(
            session, record_type=BOOKING_RECORD, record_id=booking.id, version=booking.version,
            kind="updated", changes=moved, source=source,
        )  # fmt: skip
        await record_event(
            session,
            AssetBookingMoved(
                booking_id=booking.id, asset_id=survivor.id, from_asset_id=merged.id,
                borrower_id=booking.borrower_id, merge_id=merge_id,
            ),
            aggregate_id=booking.id,
            aggregate_version=booking.version,
        )  # fmt: skip
    # Once, loan or not: the duplicate no longer holds anyone, so a restore never brings back a
    # second "held" copy, and its pending acknowledgements are no longer asked. Its state stays
    # as the merge leaves it (no automatic move to stock).
    if holder_of(merged) is not None:
        await set_holder(
            session, subject, merged.id, None, expected_version=merged.version, source=source,
            reason=label(survivor), follow_state=False,
        )  # fmt: skip
    await _withdraw_acknowledgements(session, subject, merged)
    return survivor


def _mapping(
    survivor: Asset, merged: Asset, choices: Mapping[str, str], *, money: bool
) -> list[dict[str, str]]:
    mapping: list[dict[str, str]] = []
    for name in MERGE_FIELDS:
        mine, theirs = getattr(survivor, name), getattr(merged, name)
        if name in MONEY_CHOICES and not money:
            side = MergeSide.SURVIVOR  # D-157: money the person may not see stays as it is
        else:
            side = MergeSide(choices.get(name, default_side(mine, theirs)))
        mapping.append({"field": name, "side": side.value})
    return mapping


async def merge(  # noqa: PLR0913 - the two assets, their versions, the choices and the source
    session: AsyncSession,
    subject: Subject,
    survivor_id: uuid.UUID,
    merged_id: uuid.UUID,
    *,
    survivor_version: int,
    merged_version: int,
    choices: Mapping[str, str],
    source: Source,
) -> MergeResult:
    """Merge `merged_id` into `survivor_id` with the person's field choices (If-Match on both)."""
    survivor, merged = await _manageable(session, subject, survivor_id, merged_id)
    await _may_trash(session, subject, merged)
    for row, expected in ((survivor, survivor_version), (merged, merged_version)):
        if row.version != expected:
            raise await stale_version(
                session, row, expected_version=expected, record_type=RECORD_TYPE,
                record_id=row.id,
            )  # fmt: skip
    money = sees_money(subject)
    _refuse(merge_choice_problems(choices, sees_money=money))
    await _blockers(survivor, merged)
    found = await holds(session, survivor, merged)
    refused = refusal(found, survivor, merged)
    if refused is not None:  # nothing has changed yet: the person resolves it first
        raise Conflict(code=refused[0], params=refused[1])
    mapping = _mapping(survivor, merged, choices, money=money)
    values = {
        m["field"]: getattr(merged, m["field"])
        for m in mapping
        if m["side"] == MergeSide.MERGED
        and getattr(merged, m["field"]) != getattr(survivor, m["field"])
    }
    if values:
        survivor = await update_asset(
            session, subject, survivor.id, values, expected_version=survivor.version,
            source=source,
        )  # fmt: skip
    moved = await _move_parts(session, subject, survivor, merged, source)
    merge_id = new_id()
    survivor = await _move_holds(
        session, subject, found, survivor, merged, merge_id=merge_id, source=source
    )
    moved.update(found.counts)
    port = linked_port()
    if port is None:  # work items registers it at start-up; without it no link moves (lane A)
        log.warning("asset_merge_without_linked_port", merged_id=str(merged.id))
    moved["work_items"] = (
        await port.repoint_links(
            session, merged.id, survivor.id, from_label=label(merged), to_label=label(survivor),
            source=source,
        )
        if port is not None
        else 0
    )  # fmt: skip
    merged.deleted_at = datetime.now(UTC)
    await _saved(
        session,
        subject,
        merged,
        [Change("deleted", old=False, new=True), Change(MERGED_INTO, None, label(survivor))],
        action="deleted",
        source=source,
    )
    await _saved(
        session, subject, survivor, [Change(MERGED_FROM, None, label(merged))],
        action="updated", source=source,
    )  # fmt: skip
    record = AssetMerge(
        id=merge_id,
        tenant_id=_tenant(session),
        created_by=subject.user_id,
        survivor_id=survivor.id,
        merged_id=merged.id,
        merged_tag=merged.tag,
        merged_serial=merged.serial_number,
        merged_barcode=merged.barcode,
        mapping=mapping,
    )
    session.add(record)
    await session.flush()
    return MergeResult(survivor=survivor, merge=record, mapping=mapping, moved=moved)


async def _move_parts(
    session: AsyncSession, subject: Subject, survivor: Asset, merged: Asset, source: Source
) -> dict[str, int]:
    """Cost lines, notes, components, static groups and relationships go to the survivor."""
    moved: dict[str, int] = {}
    for model, key in ((AssetCost, "costs"), (AssetNote, "notes")):
        result = await session.execute(
            update(model)
            .where(model.asset_id == merged.id, model.deleted_at.is_(None))
            .values(asset_id=survivor.id, version=model.version + 1, updated_by=subject.user_id)
        )
        moved[key] = int(result.rowcount)  # type: ignore[attr-defined]  # a CursorResult
    if moved["costs"]:
        await valuations.refresh(session, survivor)  # its cost of ownership grows at once
    children = list(
        await session.scalars(
            select(Asset).where(Asset.parent_asset_id == merged.id, Asset.deleted_at.is_(None))
        )
    )
    for child in children:  # through the holder change, so holdings and history stay right
        await set_holder(
            session, subject, child.id, Holder("asset", survivor.id),
            expected_version=child.version, source=source,
        )  # fmt: skip
    moved["components"] = len(children)
    moved["groups"] = await _move_groups(session, subject, survivor, merged)
    moved["relationships"] = await _move_relationships(session, subject, survivor, merged)
    return moved


async def _move_groups(
    session: AsyncSession, subject: Subject, survivor: Asset, merged: Asset
) -> int:
    """The survivor joins the merged asset's static groups (the merged keeps its own)."""
    groups = list(
        await session.scalars(
            select(AssetGroupMember.group_id)
            .join(AssetGroup, AssetGroup.id == AssetGroupMember.group_id)
            .where(AssetGroupMember.asset_id == merged.id, AssetGroup.deleted_at.is_(None))
        )
    )
    joined = 0
    for group_id in groups:
        has = await session.scalar(
            select(AssetGroupMember.group_id).where(
                AssetGroupMember.group_id == group_id, AssetGroupMember.asset_id == survivor.id
            )
        )
        if has is None:
            session.add(
                AssetGroupMember(
                    tenant_id=survivor.tenant_id,
                    group_id=group_id,
                    asset_id=survivor.id,
                    created_by=subject.user_id,
                )
            )
            joined += 1
    await session.flush()
    return joined


async def _move_relationships(
    session: AsyncSession, subject: Subject, survivor: Asset, merged: Asset
) -> int:
    """The merged asset's relationships move to the survivor (a duplicate or self-link goes).

    A relationship that would duplicate one or link the survivor to itself is soft-deleted.
    """
    rows = list(
        await session.scalars(
            select(AssetRelationship).where(
                or_(
                    AssetRelationship.from_asset_id == merged.id,
                    AssetRelationship.to_asset_id == merged.id,
                ),
                AssetRelationship.deleted_at.is_(None),
            )
        )
    )
    moved = 0
    for rel in rows:
        start = survivor.id if rel.from_asset_id == merged.id else rel.from_asset_id
        end = survivor.id if rel.to_asset_id == merged.id else rel.to_asset_id
        twin = await session.scalar(
            select(func.count())
            .select_from(AssetRelationship)
            .where(
                AssetRelationship.from_asset_id == start,
                AssetRelationship.to_asset_id == end,
                AssetRelationship.kind == rel.kind,
                AssetRelationship.deleted_at.is_(None),
                AssetRelationship.id != rel.id,
            )
        )
        rel.version += 1
        rel.updated_by = subject.user_id
        if start == end or twin:
            rel.deleted_at = datetime.now(UTC)
            continue
        rel.from_asset_id, rel.to_asset_id = start, end
        moved += 1
    await session.flush()
    return moved


# --- the alias: a merged asset's identifiers and ID find the survivor ---------------------------


def alias_survivors(text: str) -> Any:  # noqa: ANN401 - a SQLAlchemy select of survivor IDs
    """The survivors whose merged assets' tag, serial or barcode is `text` (any case)."""
    wanted = text.strip().lower()
    return select(AssetMerge.survivor_id).where(
        AssetMerge.restored_at.is_(None),
        AssetMerge.deleted_at.is_(None),
        or_(
            func.lower(AssetMerge.merged_tag) == wanted,
            func.lower(AssetMerge.merged_serial) == wanted,
            func.lower(AssetMerge.merged_barcode) == wanted,
        ),
    )


async def survivor_of(session: AsyncSession, merged_id: uuid.UUID) -> uuid.UUID | None:
    """The live asset a merged asset went into (following a chain of merges), or None."""
    seen: set[uuid.UUID] = set()
    current: uuid.UUID | None = None
    wanted = merged_id
    while wanted not in seen:
        seen.add(wanted)
        found = await session.scalar(
            select(AssetMerge.survivor_id).where(
                AssetMerge.merged_id == wanted,
                AssetMerge.restored_at.is_(None),
                AssetMerge.deleted_at.is_(None),
            )
        )
        if found is None:
            break
        current = wanted = found
    return current


async def live_merge_of(session: AsyncSession, merged_id: uuid.UUID) -> AssetMerge | None:
    """The merge that put this asset in the trash, while its alias holds."""
    found: AssetMerge | None = await session.scalar(
        select(AssetMerge)
        .where(
            AssetMerge.merged_id == merged_id,
            AssetMerge.restored_at.is_(None),
            AssetMerge.deleted_at.is_(None),
        )
        .with_for_update()
    )
    return found
