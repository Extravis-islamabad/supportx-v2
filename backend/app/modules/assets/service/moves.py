"""Moving an asset between states through its life cycle (WP-049a s3; REQ-AST-012, 013).

- **Which moves:** the life cycle of the asset's product type, the nearest type up the tree that
  names one, else the tenant's default life cycle. Only its listed moves are allowed; anything
  else is refused with the moves that are (409 `asset_move_not_allowed`).
- **What a move asks for:** a reason when the move or the target state requires one (REQ-AST-013
  AC1), the fields the move lists as required, and the move's permission when it names one
  (Appendix A: back to stock from retired needs `assets.reinstate`).
- **Licence (D-141):** an IT asset leaving `disposed` would take a slot again. The seeded life
  cycle has no way out of disposed, but an admin's may, so the slot is reserved race-safely.
- **Who (D-157):** `assets.manage` on the asset, or a technician whose own ticket links it while
  its requester (or the requester's department) holds it (`ticket_access`); that path never
  moves it to a retired or disposed state (`asset_move_not_allowed_through_ticket`).
- The move is one save of `state_id`: field history with the reason, its event on the outbox,
  If-Match on the version read. Nothing here deletes data.
- **Disposal approval (WP-065 B9; D-232):** a move into a disposed-category state is refused
  (`asset_disposal_needs_approval`) where the tenant's setting asks for approval and no approved
  request is handed down: the one check every path into disposed goes through (lane A's item 3).
- **Data wipe (D-257):** the same check refuses a device whose type stores data without a live
  wipe record (`asset_disposal_wipe_required`); a move into a disposed state then consumes the
  record and the history names the rule that applied (`disposal_wipes.settle`).
"""

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, PermissionDenied
from app.modules.assets.domain.assets import counts_toward_limit
from app.modules.assets.domain.catalogue import AssetStateCategory, Problem
from app.modules.assets.infra.models import (
    Asset,
    AssetDisposalRequest,
    AssetLifeCycle,
    AssetLifeCycleTransition,
    AssetLoanItem,
    AssetProductType,
    AssetState,
)
from app.modules.assets.service import disposal_wipes
from app.modules.assets.service.assets import (
    MANAGE,
    RECORD_TYPE,
    _refuse,
    _reserve,
    _saved,
    _visible,
    writable,
)
from app.modules.assets.service.disposal_requests import disposal_refusal, require_approval
from app.modules.assets.service.ticket_access import ticket_grants
from app.modules.identity_access import Subject
from app.shared.history import Change, Source
from app.shared.history.conflicts import stale_version

REASON_MAX = 1000
# D-157: the end of an asset's life (retired, disposed) is never reached through a ticket.
END_OF_LIFE = frozenset({AssetStateCategory.RETIRED, AssetStateCategory.DISPOSED})


@dataclass(frozen=True, slots=True)
class MoveOption:
    """One move the asset may make now, as its screen offers it."""

    to_state: AssetState
    reason_required: bool
    required_fields: tuple[str, ...]
    permission: str | None
    allowed: bool  # False: the person lacks the move's permission (shown, not offered)


async def _life_cycle_id(session: AsyncSession, product_type_id: uuid.UUID) -> uuid.UUID | None:
    """The nearest life cycle up the type tree, else the tenant's default."""
    node = await session.get(AssetProductType, product_type_id)
    while node is not None:
        if node.life_cycle_id is not None:
            return node.life_cycle_id
        node = (
            None if node.parent_id is None else await session.get(AssetProductType, node.parent_id)
        )
    found: uuid.UUID | None = await session.scalar(
        select(AssetLifeCycle.id).where(
            AssetLifeCycle.is_default, AssetLifeCycle.deleted_at.is_(None)
        )
    )
    return found


async def _moves(session: AsyncSession, row: Asset) -> list[AssetLifeCycleTransition]:
    cycle = await _life_cycle_id(session, row.product_type_id)
    if cycle is None:
        return []
    return list(
        await session.scalars(
            select(AssetLifeCycleTransition).where(
                AssetLifeCycleTransition.life_cycle_id == cycle,
                AssetLifeCycleTransition.from_state_id == row.state_id,
            )
        )
    )


async def move_options(
    session: AsyncSession, subject: Subject, asset_id: uuid.UUID
) -> list[MoveOption]:
    """The moves the asset's life cycle lists from its state now (for its screen)."""
    row = await _visible(session, subject, asset_id)
    full = subject.holds(MANAGE)
    through_ticket = not full and await ticket_grants(session, subject, row)  # D-157
    states = {
        s.id: s
        for s in await session.scalars(select(AssetState).where(AssetState.deleted_at.is_(None)))
    }
    options = [
        MoveOption(
            to_state=states[move.to_state_id],
            reason_required=move.reason_required or states[move.to_state_id].reason_required,
            required_fields=tuple(move.required_fields or ()),
            permission=move.permission,
            allowed=(
                full or (through_ticket and states[move.to_state_id].category not in END_OF_LIFE)
            )
            and (move.permission is None or subject.holds(move.permission)),
        )
        for move in await _moves(session, row)
        if move.to_state_id in states
    ]
    return sorted(options, key=lambda o: (o.to_state.sort, str(o.to_state.id)))


def _missing(row: Asset, fields: tuple[str, ...]) -> list[Problem]:
    """Required fields of the move that the asset leaves empty (a custom one: `custom.<key>`)."""
    problems: list[Problem] = []
    for name in fields:
        value: Any = (
            row.custom.get(name.removeprefix("custom."))
            if name.startswith("custom.")
            else getattr(row, name, None)
        )
        if value is None or (isinstance(value, str) and not value.strip()):
            problems.append(Problem(name, "required_for_move"))
    return problems


async def move_asset(  # noqa: PLR0913 - the asset, where to, why, the If-Match, the source, the approval
    session: AsyncSession,
    subject: Subject,
    asset_id: uuid.UUID,
    *,
    to_state_id: uuid.UUID,
    reason: str | None,
    expected_version: int,
    source: Source,
    approval: AssetDisposalRequest | None = None,
) -> Asset:
    """Move the asset to `to_state_id` along its life cycle (with a reason where asked).

    A new refusal here needs the same pre-check in `move_quietly` (REQ-AST-015), so an automatic
    move skips quietly instead of failing the holder change that triggered it. `approval`: the
    approved disposal request being carried out (only `dispose_asset` hands one down, D-232).
    """
    row, through_ticket = await writable(session, subject, asset_id)  # D-157: a ticket too
    if row.version != expected_version:
        raise await stale_version(
            session, row, expected_version=expected_version, record_type=RECORD_TYPE,
            record_id=row.id,
        )  # fmt: skip
    moves = {m.to_state_id: m for m in await _moves(session, row)}
    move = moves.get(to_state_id)
    target = await session.get(AssetState, to_state_id)
    if move is None or target is None or target.deleted_at is not None:
        raise Conflict(
            code="asset_move_not_allowed",
            params={"allowed": len(moves)},  # the screen lists them (GET .../moves)
        )
    if through_ticket and target.category in END_OF_LIFE:
        # D-157 (lane B review): retiring or disposing has its own process and money; never
        # through a technician's ticket.
        raise PermissionDenied(code="asset_move_not_allowed_through_ticket")
    if move.permission is not None and not subject.holds(move.permission):
        raise PermissionDenied(params={"permission": move.permission})
    await require_approval(session, row, target, approval)  # D-232: the one check
    text = (reason or "").strip()
    problems: list[Problem] = []
    if (move.reason_required or target.reason_required) and not text:
        problems.append(Problem("reason", "required"))
    if len(text) > REASON_MAX:
        problems.append(Problem("reason", "value_too_long", (("max", REASON_MAX),)))
    problems += _missing(row, tuple(move.required_fields or ()))
    _refuse(problems)
    before = await session.get(AssetState, row.state_id)
    kind = await session.get(AssetProductType, row.product_type_id)
    assert before is not None  # noqa: S101 - a foreign key holds it
    assert kind is not None  # noqa: S101 - a foreign key holds it
    counted = counts_toward_limit(kind.category, kind.kind, before.category)
    if not counted and counts_toward_limit(kind.category, kind.kind, target.category):
        await _reserve(session)
    if target.category == AssetStateCategory.DISPOSED:
        # D-257: the record is used up and the rule said, just before the move's own save (so
        # the move stays the newest line of the history, as before).
        await disposal_wipes.settle(session, subject.user_id, row, source=source)
    old = row.state_id
    row.state_id = target.id
    await _saved(
        session,
        subject,
        row,
        [Change("state_id", str(old), str(target.id))],
        action="updated",
        source=source,
        reason=text or None,
    )
    return row


async def _default_of(session: AsyncSession, category: AssetStateCategory) -> AssetState | None:
    found: AssetState | None = await session.scalar(
        select(AssetState).where(
            AssetState.category == category,
            AssetState.is_default_for_category,
            AssetState.deleted_at.is_(None),
        )
    )
    return found


async def _on_open_loan(session: AsyncSession, asset_id: uuid.UUID) -> bool:
    found = await session.scalar(
        select(AssetLoanItem.id).where(
            AssetLoanItem.asset_id == asset_id,
            AssetLoanItem.returned_at.is_(None),
            AssetLoanItem.deleted_at.is_(None),
        )
    )
    return found is not None


async def move_quietly(
    session: AsyncSession, subject: Subject, row: Asset, category: AssetStateCategory
) -> Asset:
    """Move the asset to the default state of `category` if its life cycle allows it now.

    For automatic moves (REQ-AST-015: a holder given or taken back). Through `move_asset`, so
    the history (source `system`, shown as automatic), the event and the live refresh are those
    of a manual move. A move the life cycle doesn't list, one that needs a reason, required
    fields or a permission the person lacks, or an asset still out on a loan: no move and no
    error, the holder change stands on its own (REQ-AST-013 wins).
    """
    target = await _default_of(session, category)
    if target is None or target.id == row.state_id or await _on_open_loan(session, row.id):
        return row
    move = next((m for m in await _moves(session, row) if m.to_state_id == target.id), None)
    if (
        move is None
        or move.reason_required
        or target.reason_required
        or (move.permission is not None and not subject.holds(move.permission))
        or _missing(row, tuple(move.required_fields or ()))
        # D-232, D-257: never disposed automatically past the approval or the data wipe.
        or await disposal_refusal(session, row, target) is not None
    ):
        return row
    return await move_asset(
        session, subject, row.id, to_state_id=target.id, reason=None,
        expected_version=row.version, source="system",
    )  # fmt: skip
