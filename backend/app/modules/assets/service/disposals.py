"""Disposing of an asset with a record (WP-049a s3; REQ-AST-017).

- **One step:** the record (date, reason, method, cost, approver) and the move to the tenant's
  default disposed state go together, in one transaction, through the life cycle's own move: a
  life cycle with no way into disposed from the asset's state refuses (409), and the move's
  reason is the disposal's reason. One record per asset.
- **Clean-up first (AC1, AC2):** other modules register a guard that names what still holds the
  asset (an open loan, allocated licences). Loans (session 5) and licences (WP-052) register
  theirs; until then nothing holds an asset.
- **Read-only after (AC3):** a disposed asset is changed only with `assets.edit_disposed`, and
  every such change asks for a reason (service/assets.py, update_asset).
- **The certificate** of data wiping or destruction is a file linked to the record (owner type
  `asset_disposal`), through the shared files API; whoever may see the asset sees it.
- **Approval first (WP-065 B9; D-232):** where the tenant's setting asks for it, the one step is
  refused (`asset_disposal_needs_approval`) unless an approved request is handed down
  (`disposal_requests.complete`); that request covers the fitted components disposed with it. A
  disposal any other way voids the asset's open request.
"""

import uuid
from collections.abc import Awaitable, Callable, Mapping
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, NotFound
from app.modules.assets.domain import disposal_wipe as wipe_rules
from app.modules.assets.domain.catalogue import AssetStateCategory, Problem
from app.modules.assets.domain.disposal import disposal_problems
from app.modules.assets.infra.models import Asset, AssetDisposal, AssetDisposalRequest, AssetState
from app.modules.assets.service.assets import (
    MANAGE,
    _refuse,
    _require,
    _visible,
    currency_problems,
)
from app.modules.assets.service.disposal_requests import require_approval, void_open
from app.modules.assets.service.moves import move_asset
from app.modules.assets.service.ownership import set_holder
from app.modules.identity_access import Subject, active_user_ids
from app.shared.clock import system_clock
from app.shared.history import Source
from app.shared.ids import new_id

if TYPE_CHECKING:
    from datetime import date

# Names what still holds an asset (a refusal code such as `asset_on_loan`), or None.
DisposalGuard = Callable[[AsyncSession, uuid.UUID], Awaitable[str | None]]
_GUARDS: list[DisposalGuard] = []


def register_disposal_guard(guard: DisposalGuard) -> None:
    """At start-up: a check run before an asset is disposed of."""
    if guard not in _GUARDS:
        _GUARDS.append(guard)


def unregister_disposal_guard(guard: DisposalGuard) -> None:
    """At shutdown."""
    if guard in _GUARDS:
        _GUARDS.remove(guard)


async def _disposed_state(session: AsyncSession) -> AssetState:
    found = await session.scalar(
        select(AssetState).where(
            AssetState.category == AssetStateCategory.DISPOSED,
            AssetState.is_default_for_category,
            AssetState.deleted_at.is_(None),
        )
    )
    if found is None:  # seeded with the catalogue; a default state cannot be removed
        raise Conflict(code="asset_no_disposed_state")
    return found


async def _approver_problems(session: AsyncSession, approver: uuid.UUID | None) -> list[Problem]:
    if approver is None:
        return []
    active = await active_user_ids(session, [approver])
    return [] if approver in active else [Problem("approved_by", "approver_not_active")]


async def _components(  # noqa: PLR0913 - the asset, its record, the source and the approval
    session: AsyncSession,
    subject: Subject,
    row: Asset,
    values: Mapping[str, Any],
    *,
    source: Source,
    approval: AssetDisposalRequest | None,
) -> None:
    """Its fitted components first (REQ-AST-026 AC2): asked, then detached or disposed too.

    Without an answer, 409 `asset_has_components` with their count, so the screen can ask.
    Disposing them uses the same record, each along its own life cycle; one that can't be
    disposed refuses the whole step (one transaction), so nothing is half done.
    """
    children = list(
        await session.scalars(
            select(Asset).where(Asset.parent_asset_id == row.id, Asset.deleted_at.is_(None))
        )
    )
    if not children:
        return
    mode = values.get("components")
    if mode is None:
        raise Conflict(code="asset_has_components", params={"count": len(children)})
    for child in children:
        if mode == "detach":
            await set_holder(
                session, subject, child.id, None, expected_version=child.version, source=source
            )
        else:
            try:
                await dispose_asset(
                    session,
                    subject,
                    child.id,
                    values,
                    expected_version=child.version,
                    source=source,
                    approval=approval,  # one approval covers the components (lane A's item 3)
                )
            except Conflict as refused:
                # D-257 (lane A's review): name the component that needs a wipe record, as the
                # parent may have its own; a deeper component's refusal already names itself.
                if refused.instance_code != wipe_rules.WIPE_REQUIRED:
                    raise
                raise Conflict(
                    code=wipe_rules.COMPONENT_WIPE_REQUIRED,
                    params={"asset": child.tag or child.name},
                ) from refused


async def get_disposal(
    session: AsyncSession, subject: Subject, asset_id: uuid.UUID
) -> AssetDisposal:
    """The asset's disposal record, for whoever may see the asset."""
    await _visible(session, subject, asset_id)
    found = await session.scalar(select(AssetDisposal).where(AssetDisposal.asset_id == asset_id))
    if found is None:
        raise NotFound(code="asset_disposal_not_found")
    return found


async def dispose_asset(  # noqa: PLR0913 - the asset, the record, the If-Match, the source, the approval
    session: AsyncSession,
    subject: Subject,
    asset_id: uuid.UUID,
    values: Mapping[str, Any],
    *,
    expected_version: int,
    source: Source,
    approval: AssetDisposalRequest | None = None,
) -> tuple[Asset, AssetDisposal]:
    """Record the disposal and move the asset to the disposed state, in one step.

    `approval`: the approved request being carried out (D-232); its values are these, locked.
    """
    _require(subject, MANAGE)
    row = await _visible(session, subject, asset_id, permission=MANAGE)
    if await session.scalar(select(AssetDisposal.id).where(AssetDisposal.asset_id == row.id)):
        raise Conflict(code="asset_already_disposed")
    target = await _disposed_state(session)
    # D-232: refused before anything else (components, guards) when approval is needed; the
    # move below checks again, as every path into a disposed state does.
    await require_approval(session, row, target, approval)
    disposed_on: date | None = values.get("disposed_on")
    approver: uuid.UUID | None = values.get("approved_by")
    currency: str | None = values.get("currency")
    problems = disposal_problems(
        disposed_on=disposed_on,
        today=system_clock.now().date(),
        method=values.get("method"),
        reason=values.get("reason"),
        cost=values.get("cost"),
        currency=currency,
    )
    if approval is None:  # an approved request's approver was checked by the engine then
        problems += await _approver_problems(session, approver)
    # D-253 (Haider 12-26): the disposal cost counts in the total cost of ownership, so it is in
    # the base currency too.
    if not any(p.field == "currency" for p in problems):
        problems += await currency_problems(session, {"currency": currency})
    _refuse(problems)
    for guard in _GUARDS:
        code = await guard(session, row.id)
        if code is not None:
            raise Conflict(code=code)
    await _components(session, subject, row, values, source=source, approval=approval)
    reason = str(values["reason"]).strip()
    moved = await move_asset(
        session,
        subject,
        row.id,
        to_state_id=target.id,
        reason=reason,
        expected_version=expected_version,
        source=source,
        approval=approval,
    )
    cost = values.get("cost")
    record = AssetDisposal(
        id=new_id(),
        tenant_id=row.tenant_id,
        created_by=subject.user_id,
        asset_id=row.id,
        disposed_on=disposed_on,
        method=values["method"],
        reason=reason,
        cost=None if cost is None else Decimal(str(cost)),
        currency=currency,
        approved_by=approver,
    )
    session.add(record)
    await session.flush()
    # Disposed another way (the setting off, or a component of an approved asset): an open
    # request of its own no longer applies (lane A's item 7).
    await void_open(session, subject.user_id, row.id, source=source, keep=approval)
    return moved, record
