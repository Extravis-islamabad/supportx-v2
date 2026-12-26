"""Who holds an asset, and its holding history (WP-049a s4; REQ-AST-018, 019, 020 for assets).

- **One holder at a time:** a person, a department or the asset it is fitted to (a monitor on a
  workstation). Giving it to another ends the current holding and starts a new one; the
  holdings are never rewritten (AC1 of 019), and a disputed acknowledgement leaves them as they
  are. An asset is never fitted to itself or inside its own children (018 AC3).
- **Its site can follow its person** (tenant setting `site_follows_owner`, 018 AC2): assigning
  takes the person's site, and when a person's site changes (identity_access's `user.updated`
  with `site_id`), every asset they hold moves with them, with history on each. The consumer is
  idempotent by event ID (the claim in processed_events); the person's site comes through
  identity_access's public `person_placement`, never its tables.
- **The state follows (REQ-AST-015):** given to a person or department while in stock, the
  asset moves to the default in-use state; taken back from them while in use, to the default
  in-stock state. Through the life cycle's own move (`moves.move_quietly`, source `system`), so
  a move it doesn't allow, a system state (on loan), an open loan, repair, retired or disposed
  leave the state as it is, with no error to the holder change.
- **Who:** `assets.manage` on the asset; a technician may fit and remove the components of an
  asset its own ticket lets it change (D-157, `ticket_access`).
- People and departments are checked through their modules (`active_user_ids`,
  `existing_departments`).
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound, PermissionDenied
from app.modules.assets.domain.catalogue import AssetTypeKind, Problem
from app.modules.assets.domain.ownership import (
    HOLDER_KINDS,
    TAKE_BACK_STATES,
    state_after_holder_change,
    would_nest_in_itself,
)
from app.modules.assets.events import AssetHolderChanged
from app.modules.assets.infra.models import (
    Asset,
    AssetAssignment,
    AssetProductType,
    AssetSettings,
    AssetState,
)
from app.modules.assets.service.acknowledgements import ask_if_needed
from app.modules.assets.service.assets import (
    MANAGE,
    RECORD_TYPE,
    VIEW,
    _refuse,
    _saved,
    _site_change_within_scope,
    _tenant,
    _visible,
    visible_ids,
)
from app.modules.assets.service.moves import move_asset, move_quietly
from app.modules.assets.service.ticket_access import refuse_field, ticket_grants
from app.modules.identity_access import Subject, active_user_ids, person_placement
from app.modules.organization import existing_departments, existing_unit_ids
from app.shared.clock import system_clock
from app.shared.events import ConsumerSpec, EventEnvelope, record_event
from app.shared.history import Change, Source
from app.shared.history.conflicts import stale_version
from app.shared.ids import new_id
from app.shared.tenants import Keep

NOT_A_COMPONENT = "asset_not_a_component"  # D-157: the narrow path fits components only
_HOLDER = "holder"  # how a refused holder change names the field (D-157)
_HOLDER_FIELD = {
    "user": "owner_user_id",
    "department": "department_id",
    "asset": "parent_asset_id",
    "location": "held_at_site_id",  # BID-011 (0294): a site, and where in it
}
PLACE_FIELDS = ("building", "floor", "room")  # where in a location's site (0293)


@dataclass(frozen=True, slots=True)
class Holder:
    """Who holds an asset: a person, a department or another asset."""

    kind: str
    id: uuid.UUID


def holder_of(row: Asset) -> Holder | None:
    """The asset's current holder, from its own columns."""
    for kind, field in _HOLDER_FIELD.items():
        value = getattr(row, field)
        if value is not None:
            return Holder(kind, value)
    return None


async def _holder_problems(
    session: AsyncSession, subject: Subject, row: Asset, holder: Holder
) -> list[Problem]:
    if holder.kind not in HOLDER_KINDS:
        return [Problem("holder_kind", "invalid_choice")]
    if holder.kind in {"user", "department", "location"}:
        found = await _live_holders(session, holder)
        return [] if holder.id in found else [Problem("holder_id", "asset_holder_not_found")]
    # Fitted to another asset: one the person may see, never itself or one of its children.
    try:
        await _visible(session, subject, holder.id)
    except (NotFound, PermissionDenied):  # the same answer either way: no such asset
        return [Problem("holder_id", "asset_holder_not_found")]
    parents = dict((await session.execute(select(Asset.id, Asset.parent_asset_id))).tuples().all())
    links = {str(k): (None if v is None else str(v)) for k, v in parents.items()}
    if would_nest_in_itself(str(row.id), str(holder.id), links):
        return [Problem("holder_id", "asset_nested_in_itself")]
    return []


async def _live_holders(session: AsyncSession, holder: Holder) -> frozenset[uuid.UUID]:
    """Which of the holder's IDs is a live person, department or site (BID-011) of the tenant."""
    if holder.kind == "user":
        return frozenset(await active_user_ids(session, [holder.id]))
    if holder.kind == "department":
        return frozenset(await existing_departments(session, [holder.id]))
    return await existing_unit_ids(session, "site", [holder.id])


async def _end_current(session: AsyncSession, asset_id: uuid.UUID) -> AssetAssignment | None:
    current = await session.scalar(
        select(AssetAssignment).where(
            AssetAssignment.asset_id == asset_id,
            AssetAssignment.ended_at.is_(None),
            AssetAssignment.deleted_at.is_(None),
        )
    )
    if current is not None:
        current.ended_at = system_clock.now()
        await session.flush()
    return current


async def _follows_site(session: AsyncSession) -> bool:
    settings = await session.get(AssetSettings, _tenant(session))
    return settings is not None and settings.site_follows_owner


def _apply_place(row: Asset, holder: Holder, place: Mapping[str, str | None]) -> list[Change]:
    """A location holder puts the asset at its site, and where in it the request says (BID-011)."""
    changes: list[Change] = []
    wanted: dict[str, Any] = {"site_id": holder.id, **{k: place[k] for k in place}}
    for field, new in wanted.items():
        old = getattr(row, field)
        if old != new:
            changes.append(
                Change(field, None if old is None else str(old), None if new is None else str(new))
            )
            setattr(row, field, new)
    return changes


async def _apply_holder(
    session: AsyncSession,
    row: Asset,
    holder: Holder | None,
    place: Mapping[str, str | None] | None = None,
) -> list[Change]:
    """Set the holder columns (and the person's site, when assets follow it); the changes."""
    changes: list[Change] = []
    for kind, field in _HOLDER_FIELD.items():
        new = holder.id if holder is not None and holder.kind == kind else None
        old = getattr(row, field)
        if old != new:
            changes.append(
                Change(field, None if old is None else str(old), None if new is None else str(new))
            )
            setattr(row, field, new)
    if holder is not None and holder.kind == "location":
        changes += _apply_place(row, holder, place or {})
    if holder is not None and holder.kind == "user" and await _follows_site(session):
        site = (await person_placement(session, holder.id)).site_id
        if site is not None and site != row.site_id:
            changes.append(
                Change("site_id", None if row.site_id is None else str(row.site_id), str(site))
            )
            row.site_id = site
    return changes


async def _is_component(session: AsyncSession, row: Asset) -> bool:
    """Whether the asset's product type is of kind component (D-141)."""
    kind = await session.get(AssetProductType, row.product_type_id)
    return kind is not None and kind.kind == AssetTypeKind.COMPONENT


def _part_parent(current: Holder | None, holder: Holder | None) -> uuid.UUID | None:
    """The asset a part is fitted into (a free part) or taken out of; None for anything else."""
    if holder is not None and holder.kind == "asset" and current is None:
        return holder.id  # fitting a free part
    if holder is None and current is not None and current.kind == "asset":
        return current.id  # taking a part out
    return None


async def _ticket_parent(
    session: AsyncSession, subject: Subject, parent_id: uuid.UUID | None
) -> bool:
    """Whether the asset a part goes into or out of is one the subject's ticket lets it change."""
    if parent_id is None:
        return False
    try:
        parent = await _visible(session, subject, parent_id)
    except (NotFound, PermissionDenied):
        return False
    return await ticket_grants(session, subject, parent)


async def _writable_holder(
    session: AsyncSession, subject: Subject, asset_id: uuid.UUID, holder: Holder | None
) -> Asset:
    """The asset whose holder changes, locked, if the subject may change it (403/404 if not).

    The narrower D-157 path only fits a component (product kind `component`) that nobody holds
    into an asset of the technician's ticket, or takes one fitted there back out: the asset of
    the ticket itself never changes hands that way (`asset_field_not_allowed`, field `holder`).
    """
    if subject.holds(MANAGE):
        try:
            return await _visible(session, subject, asset_id, permission=MANAGE)
        except PermissionDenied:
            pass  # sees it without managing it: perhaps a component of a ticket's asset
    if not subject.holds(VIEW):
        raise PermissionDenied(params={"permission": MANAGE})
    row = await _visible(session, subject, asset_id)
    if await _ticket_parent(session, subject, _part_parent(holder_of(row), holder)):
        if holder is not None and not await _is_component(session, row):
            # D-157 (lane B review): only parts are fitted this way; a free laptop fitted into
            # the requester's asset would in effect be handed to them.
            raise PermissionDenied(code=NOT_A_COMPONENT)
        await session.refresh(row, with_for_update=True)
        return row
    if await ticket_grants(session, subject, row):
        raise refuse_field(_HOLDER)  # the ticket's asset: its state, location, notes, parts
    raise PermissionDenied(params={"permission": MANAGE})


async def set_holder(  # noqa: PLR0913 - the asset, the holder, the If-Match and the source
    session: AsyncSession,
    subject: Subject,
    asset_id: uuid.UUID,
    holder: Holder | None,
    *,
    expected_version: int,
    source: Source,
    reason: str | None = None,
    follow_state: bool = True,
    then_state_id: uuid.UUID | None = None,
    then_reason: str | None = None,
    place: Mapping[str, str | None] | None = None,
) -> Asset:
    """Give the asset to `holder` (None: back to no one), with history and one holding row.

    `place` (BID-011): for a location holder, the building, floor and room in its site to set;
    a key left out keeps what the asset has.

    `reason`: kept in the history (WP-047a S5: a fulfilment hand-over names its request).
    `follow_state` False: no automatic state move (REQ-AST-015), for an asset a merge is about to
    put in the trash (its state stays as the merge leaves it).
    `then_state_id` (taking back only, REQ-AST-015 AC2): the in-stock or in-repair state the
    person picks instead of the automatic one. It is their own move along the life cycle, with
    `then_reason` where the move asks for one, so a move the life cycle refuses refuses the whole
    take-back (nothing changes), unlike the automatic move, which steps aside quietly.

    `assets.manage` on the asset, or (D-157) a technician fitting a free component into, or
    taking one out of, an asset its own ticket allows it to change (`_component_write`).
    """
    row = await _writable_holder(session, subject, asset_id, holder)
    if row.version != expected_version:
        raise await stale_version(
            session, row, expected_version=expected_version, record_type=RECORD_TYPE,
            record_id=row.id,
        )  # fmt: skip
    if holder is not None:
        _refuse(await _holder_problems(session, subject, row, holder))
    previous = holder_of(row)
    if then_state_id is not None:
        _refuse(await _take_back_problems(session, previous, holder, then_state_id))
    if previous == holder:
        # Already held so; for a location, maybe somewhere else in it (BID-011).
        return await _moved_within(
            session, subject, row, holder, place=place, source=source, reason=reason
        )
    changes = await _apply_holder(session, row, holder, place)
    # Assets that follow their holder's site move with the new holder: never out of the giver's
    # reach (lane B's #423, the same stored-scope check as create and update).
    await _site_change_within_scope(session, subject, row, changes)
    await _end_current(session, row.id)
    holding: AssetAssignment | None = None
    if holder is not None:
        holding = AssetAssignment(
            id=new_id(),
            tenant_id=row.tenant_id,
            created_by=subject.user_id,
            asset_id=row.id,
            holder_kind=holder.kind,
            holder_id=holder.id,
            started_at=system_clock.now(),
            source=source,  # where the change came from, as its history says
        )
        session.add(holding)
    await _saved(session, subject, row, changes, action="updated", source=source, reason=reason)
    if holding is not None:
        await session.flush()
        await ask_if_needed(session, row, holding, subject.user_id)
    # "My assets" of the people before and after refresh live (REQ-AST-024 AC3): IDs only.
    people = sorted({h.id for h in (previous, holder) if h is not None and h.kind == "user"})
    if people:
        await record_event(
            session,
            AssetHolderChanged(asset_id=row.id, people=people),
            aggregate_id=row.id,
            aggregate_version=row.version,
        )
    if then_state_id is not None:
        return await _picked_state(
            session, subject, row, then_state_id, reason=then_reason, source=source
        )
    if not follow_state:
        return row
    return await _state_follows_holder(session, subject, row, previous, holder)


async def _moved_within(  # noqa: PLR0913 - the asset, where to, and the save's context
    session: AsyncSession,
    subject: Subject,
    row: Asset,
    holder: Holder | None,
    *,
    place: Mapping[str, str | None] | None,
    source: Source,
    reason: str | None,
) -> Asset:
    """The same holder: a location's building, floor or room may still change (BID-011).

    The holding stays as it is (no new history row of who holds it); the asset's own fields
    change, with field history, its event and the scope check of any save.
    """
    if holder is None or not place:
        return row  # nothing to record
    changes = await _apply_holder(session, row, holder, place)
    if changes:
        await _site_change_within_scope(session, subject, row, changes)
        await _saved(session, subject, row, changes, action="updated", source=source, reason=reason)
    return row


async def _picked_state(  # noqa: PLR0913 - the asset, the pick, its reason and the source
    session: AsyncSession,
    subject: Subject,
    row: Asset,
    state_id: uuid.UUID,
    *,
    reason: str | None,
    source: Source,
) -> Asset:
    """The state the person picked on taking back (AST-015 AC2): their own move, refused as any."""
    if state_id == row.state_id:
        return row
    return await move_asset(
        session, subject, row.id, to_state_id=state_id, reason=reason,
        expected_version=row.version, source=source,
    )  # fmt: skip


async def _take_back_problems(
    session: AsyncSession, previous: Holder | None, holder: Holder | None, state_id: uuid.UUID
) -> list[Problem]:
    """A picked state only when taking back, and only an in-stock or in-repair one (AST-015 AC2).

    An asset nobody holds has nothing to take back: refused, never a 200 that moves nothing
    (lane C's #821 note; the plain move is the way to change its state).
    """
    if holder is not None:
        return [Problem("then_state_id", "asset_take_back_only")]
    if previous is None:
        return [Problem("then_state_id", "asset_not_held")]
    state = await session.get(AssetState, state_id)
    if state is None or state.deleted_at is not None:
        return [Problem("then_state_id", "asset_state_not_found")]
    if state.category not in TAKE_BACK_STATES:
        return [Problem("then_state_id", "asset_take_back_state_not_allowed")]
    return []


async def _state_follows_holder(
    session: AsyncSession,
    subject: Subject,
    row: Asset,
    previous: Holder | None,
    holder: Holder | None,
) -> Asset:
    """In stock -> in use when given to someone; back when taken from them (REQ-AST-015)."""
    state = await session.get(AssetState, row.state_id)
    if state is None:
        return row
    target = state_after_holder_change(
        category=state.category,
        system_state=state.system,
        before=None if previous is None else previous.kind,
        after=None if holder is None else holder.kind,
    )
    if target is None:
        return row
    return await move_quietly(session, subject, row, target)


async def holdings(
    session: AsyncSession, subject: Subject, asset_id: uuid.UUID
) -> list[AssetAssignment]:
    """Every holding of the asset, newest first (REQ-AST-019 AC1)."""
    await _visible(session, subject, asset_id)
    rows = await session.scalars(
        select(AssetAssignment)
        .where(AssetAssignment.asset_id == asset_id, AssetAssignment.deleted_at.is_(None))
        .order_by(AssetAssignment.started_at.desc(), AssetAssignment.id.desc())
    )
    return list(rows)


async def held_by(
    session: AsyncSession, subject: Subject, holder: Holder
) -> list[tuple[Asset, AssetAssignment]]:
    """Every asset the person or department holds or held, newest first (019 AC2, 020).

    Only the assets the person asking may see (the list's own scope rule).
    """
    rows = await session.execute(
        select(Asset, AssetAssignment)
        .join(Asset, Asset.id == AssetAssignment.asset_id)
        .where(
            AssetAssignment.holder_kind == holder.kind,
            AssetAssignment.holder_id == holder.id,
            AssetAssignment.deleted_at.is_(None),
            Asset.deleted_at.is_(None),  # removed: left out
            Asset.id.in_(visible_ids(subject)),  # hidden: left out, never named (ADR-053)
        )
        .order_by(AssetAssignment.started_at.desc(), AssetAssignment.id.desc())
    )
    return [(asset, holding) for asset, holding in rows.tuples()]


async def move_with_owner(session: AsyncSession, user_id: uuid.UUID) -> int:
    """The person's site changed: their assets follow, with history; how many moved (018 AC2)."""
    if not await _follows_site(session):
        return 0
    site = (await person_placement(session, user_id)).site_id
    if site is None:
        return 0
    rows = list(
        await session.scalars(
            select(Asset).where(
                Asset.owner_user_id == user_id,
                Asset.deleted_at.is_(None),
                Asset.site_id.is_distinct_from(site),
            )
        )
    )
    for row in rows:
        old = row.site_id
        row.site_id = site
        await _saved(
            session, None, row,
            [Change("site_id", None if old is None else str(old), str(site))],
            action="updated", source="system",
        )  # fmt: skip
    return len(rows)


async def _on_user_updated(envelope: EventEnvelope, session: AsyncSession | None) -> None:
    assert session is not None  # noqa: S101 - transactional consumer
    if "site_id" not in (envelope.payload.get("changed_fields") or []):
        return
    await move_with_owner(session, uuid.UUID(str(envelope.payload["user_id"])))


OWNER_SITE_CHANGED = ConsumerSpec(
    name="assets__owner_site_changed",
    event_types=("identity_access.user.updated",),
    handler=_on_user_updated,
    when_read_only=Keep("D-201: consistency, assets follow their owner"),
)
