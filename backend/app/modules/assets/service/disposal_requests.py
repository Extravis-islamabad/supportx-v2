"""Disposal approval: request → approve or reject → dispose (WP-065 B9; D-232, REQ-AST-064).

- **The setting** (asset settings, `config.assets`, history and audit): `off` keeps today's
  one-step disposal exactly; `all` or `product_types` (a listed type covers its subtree, resolved
  when a disposal is requested or tried) needs an approved request first. The stages name people,
  groups or roles (resolved NOW, when a request is raised, so later changes never re-route an open
  round), optionally after the asset's cost-centre owner (B7; skipped when the asset has no cost
  centre or its owner is not active).
- **The one check** (lane A's review, item 3): `require_approval` runs inside `moves.move_asset`,
  the only place an existing asset's state is written by a person, and before the overdue-scan
  rule's own move. Every path to a disposed-category state (the move, bulk moves, an audit's fix,
  the disposal itself) hits it; without an approved request for that asset (or an asset above it
  whose request covers its fitted components) it refuses `asset_disposal_needs_approval`.
  D-257 adds the data wipe to the same check (`disposal_refusal`): a device whose type stores
  data, with no live wipe record, is refused `asset_disposal_wipe_required` (disposal_wipes.py),
  approved request or not; the request stays approved and its completion is checked.
- **The engine** (work_items, through procurement's public approvals port: assets can't import
  work_items, the same cycle as procurement's): kind `asset_disposal`, money (the requester, or
  anyone deciding for them, never approves; a refusal is audited). A stage that resolves only to
  the requester, or to nobody, goes to the approval administrators (D-223), never approved
  automatically and never skipped.
- **The decision comes back by event** (`work_items.approval.decided`): approved → approved,
  rejected → rejected (the asset unchanged). Applied to the request's current round while it is
  pending only (a replay or an older round changes nothing).
- **Completion** (D-232 Q2 (a), lane A item 4): an asset manager presses "Dispose": the approved
  values, locked, go through `dispose_asset` (guards and the life cycle checked again then), with
  `approved_by` the final approver. The setting turned off, or the type moved out of scope, after
  approval: it still disposes as approved, and the audit entry says so.
- **Void:** a request still open when the asset is disposed another way, trashed or restored is
  voided (its pending round cancelled).
- Every step: the request's version, its event on the outbox, a history line on the asset
  (`disposal_request`, the status codes), in the caller's transaction.
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SESSION_TENANT_KEY
from app.core.errors import Conflict, NotFound
from app.modules.assets.domain import disposal_approval as policy
from app.modules.assets.domain.catalogue import AssetStateCategory, Problem
from app.modules.assets.domain.disposal import disposal_problems
from app.modules.assets.domain.disposal_approval import (
    DisposalApprovalMode,
    DisposalRequestStatus,
    DisposalStage,
)
from app.modules.assets.events import (
    DisposalRequestCompleted,
    DisposalRequestDecided,
    DisposalRequestEvent,
    DisposalRequestRaised,
    DisposalRequestVoided,
    DisposalRequestWithdrawn,
)
from app.modules.assets.infra.models import (
    Asset,
    AssetDisposal,
    AssetDisposalApprovalType,
    AssetDisposalRequest,
    AssetProductType,
    AssetSettings,
    AssetState,
)
from app.modules.assets.service import catalogue
from app.modules.assets.service.assets import (
    MANAGE,
    RECORD_TYPE,
    VIEW_FINANCIALS,
    _refuse,
    _require,
    _visible,
    currency_problems,
)
from app.modules.assets.service.disposal_wipes import wipe_refusal, wipe_required
from app.modules.identity_access import Subject, active_user_ids, role_member_ids, user_names
from app.modules.organization import active_groups, cost_centre_refs, users_in_groups
from app.modules.procurement import (
    ApprovalRequestSubject,
    ApprovalRound,
    ApprovalStagePlan,
    ApprovalSummaryOut,
    SummaryLineOut,
    approval_engine,
    approval_engine_or_none,
    approval_kind,
)
from app.shared.clock import system_clock
from app.shared.events import EventEnvelope, record_event
from app.shared.history import Change, ChangeKind, Source, record_changes
from app.shared.history.conflicts import stale_version
from app.shared.ids import new_id

KIND = "asset_disposal"
OWN_SIDE_AUDIT = "asset.disposal_approval_own_side"
REQUEST_RECORD = "asset_disposal_request"
HISTORY_FIELD = "disposal_request"  # the line on the asset's history: old and new status codes
DECIDED = "work_items.approval.decided"
# The engine's own limit on one stage's people (work_items/domain/approval_subjects.py).
ENGINE_APPROVERS_MAX = 50
DISPLAY_ID_MAX = 40  # the engine's subject display ID

_EVENTS: Mapping[DisposalRequestStatus, type[DisposalRequestEvent]] = {
    DisposalRequestStatus.PENDING: DisposalRequestRaised,
    DisposalRequestStatus.APPROVED: DisposalRequestDecided,
    DisposalRequestStatus.REJECTED: DisposalRequestDecided,
    DisposalRequestStatus.WITHDRAWN: DisposalRequestWithdrawn,
    DisposalRequestStatus.COMPLETED: DisposalRequestCompleted,
    DisposalRequestStatus.VOIDED: DisposalRequestVoided,
}
_OUTCOMES = {"approved": DisposalRequestStatus.APPROVED, "rejected": DisposalRequestStatus.REJECTED}


def _tenant(session: AsyncSession) -> uuid.UUID:
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    return tenant


# --- the policy: does the setting apply to this asset? -----------------------------------------


async def _settings_row(session: AsyncSession) -> AssetSettings | None:
    """The tenant's settings, or None before anyone used the catalogue (then: off)."""
    return await session.get(AssetSettings, _tenant(session))


async def _listed_types(session: AsyncSession) -> frozenset[uuid.UUID]:
    return frozenset(await session.scalars(select(AssetDisposalApprovalType.product_type_id)))


async def _ancestors(
    session: AsyncSession, type_id: uuid.UUID
) -> dict[uuid.UUID, uuid.UUID | None]:
    """{type: parent} from the asset's type up to its root (the identity map keeps them)."""
    parents: dict[uuid.UUID, uuid.UUID | None] = {}
    node: uuid.UUID | None = type_id
    while node is not None and node not in parents:
        found = await session.get(AssetProductType, node)
        parents[node] = None if found is None else found.parent_id
        node = parents[node]
    return parents


async def applies_to(session: AsyncSession, asset: Asset) -> bool:
    """Whether disposing of `asset` needs an approved request under the tenant's setting now."""
    settings = await _settings_row(session)
    if settings is None:
        return False
    mode = DisposalApprovalMode(settings.disposal_approval_mode)
    if mode is DisposalApprovalMode.OFF:
        return False
    if mode is DisposalApprovalMode.ALL:
        return True
    return policy.applies(
        mode,
        asset.product_type_id,
        await _ancestors(session, asset.product_type_id),
        await _listed_types(session),
    )


async def _covers(session: AsyncSession, approval: AssetDisposalRequest, asset: Asset) -> bool:
    """The approved request is the asset's own, or an asset's above it (its fitted components).

    One approval covers the components disposed with the asset (lane A's item 3): the disposal
    cascades down `parent_asset_id`, so the request's asset is the asset or one of its holders.
    """
    if approval.status != DisposalRequestStatus.APPROVED or approval.deleted_at is not None:
        return False
    seen: set[uuid.UUID] = set()
    node: Asset | None = asset
    while node is not None and node.id not in seen:
        if node.id == approval.asset_id:
            return True
        seen.add(node.id)
        node = (
            None if node.parent_asset_id is None else await session.get(Asset, node.parent_asset_id)
        )
    return False


async def needs_approval(
    session: AsyncSession,
    asset: Asset,
    target: AssetState,
    approval: AssetDisposalRequest | None = None,
) -> bool:
    """Whether moving `asset` to `target` is refused for want of an approved disposal request."""
    if target.category != AssetStateCategory.DISPOSED:
        return False
    if approval is not None and await _covers(session, approval, asset):
        return False
    return await applies_to(session, asset)


async def disposal_refusal(
    session: AsyncSession,
    asset: Asset,
    target: AssetState,
    approval: AssetDisposalRequest | None = None,
) -> str | None:
    """Why moving `asset` to `target` is refused now (a code), or None: the one check's answer.

    First the approval (D-232: `asset_disposal_needs_approval`), then the data wipe (D-257:
    `asset_disposal_wipe_required`, the type's answer read now). A target that is not a
    disposed-category state: None (today's behaviour exactly).
    """
    if target.category != AssetStateCategory.DISPOSED:
        return None
    if await needs_approval(session, asset, target, approval):
        return "asset_disposal_needs_approval"
    return await wipe_refusal(session, asset)


async def require_approval(
    session: AsyncSession,
    asset: Asset,
    target: AssetState,
    approval: AssetDisposalRequest | None = None,
) -> None:
    """THE check (lane A's item 3): refuse a move into a disposed state the setting holds back.

    Setting off, or a target that is not a disposed-category state: nothing changes (today's
    behaviour exactly). Otherwise only an approved request for the asset (or the asset that holds
    it, for fitted components), handed down by `complete`, lets the move through; and a device
    that stores data needs its live wipe record (D-257), whichever way it is disposed of.
    """
    code = await disposal_refusal(session, asset, target, approval)
    if code is not None:
        raise Conflict(code=code)


# --- who approves: the stages, resolved now ----------------------------------------------------


async def _people(session: AsyncSession, stage: DisposalStage) -> tuple[uuid.UUID, ...]:
    """The stage's people now: named people still active, groups' members, roles' holders."""
    found: list[uuid.UUID] = []
    if stage.people:
        active = await active_user_ids(session, list(stage.people))
        found += [p for p in stage.people if p in active]
    if stage.groups:
        live = await active_groups(session, frozenset(stage.groups))
        if live:
            found += list(await session.scalars(users_in_groups(live)))
    if stage.roles:
        for members in (await role_member_ids(session, stage.roles)).values():
            found += sorted(members)
    return tuple(dict.fromkeys(found))  # each once, in order


async def _owner_stage(session: AsyncSession, asset: Asset) -> ApprovalStagePlan | None:
    """B7: the asset's cost-centre owner, when it has one and they are active; else no stage."""
    if asset.cost_centre_id is None:
        return None
    centre = (await cost_centre_refs(session, [asset.cost_centre_id]))[asset.cost_centre_id]
    owner = centre.owner_id
    if centre.gone or owner is None or owner not in await active_user_ids(session, [owner]):
        return None
    return ApprovalStagePlan(approvers=(owner,), rule="any")


async def plan_for(
    session: AsyncSession, settings: AssetSettings, asset: Asset
) -> list[ApprovalStagePlan]:
    """The request's stages with their people resolved now (never re-routed later).

    A stage left with nobody, or only the requester, is NOT refused here: the engine opens it for
    the approval administrators (D-223), never approves it, never skips it.
    """
    plan: list[ApprovalStagePlan] = []
    if settings.disposal_approval_owner_first:
        owner = await _owner_stage(session, asset)
        if owner is not None:
            plan.append(owner)
    for number, stage in enumerate(policy.stages_of(settings.disposal_approval_stages), start=1):
        people = await _people(session, stage)
        if len(people) > ENGINE_APPROVERS_MAX:
            raise Conflict(
                code="asset_disposal_too_many_approvers",
                params={"stage": number, "max": ENGINE_APPROVERS_MAX},
            )
        plan.append(ApprovalStagePlan(approvers=people, rule=stage.rule.value))
    if not plan:  # the setting can't be saved like this; fail closed if it ever is
        raise Conflict(code="asset_disposal_no_stages")
    return plan


# --- the request's steps -----------------------------------------------------------------------


def _subject(asset: Asset, row: AssetDisposalRequest) -> ApprovalRequestSubject:
    label = (asset.tag or asset.name).strip() or str(asset.id)
    return ApprovalRequestSubject(
        kind=KIND,
        id=row.id,
        title=asset.name,
        display_id=label[:DISPLAY_ID_MAX],
        requester_id=row.requester_id,
    )


async def _history(  # noqa: PLR0913 - the asset's line: which request, from and to, who, where from
    session: AsyncSession,
    asset_id: uuid.UUID,
    old: DisposalRequestStatus | None,
    new: DisposalRequestStatus,
    *,
    kind: ChangeKind,
    source: Source,
) -> None:
    """A line on the asset's history (its version unchanged: a part of the record, ADR-026)."""
    asset = await session.get(Asset, asset_id)
    if asset is None:
        return
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=asset.id,
        version=asset.version,
        kind=kind,
        changes=[Change(HISTORY_FIELD, None if old is None else old.value, new.value)],
        source=source,
    )


async def _emit(session: AsyncSession, row: AssetDisposalRequest) -> None:
    status = DisposalRequestStatus(row.status)
    await record_event(
        session,
        _EVENTS[status](request_id=row.id, asset_id=row.asset_id, status=status.value),
        aggregate_id=row.id,
        aggregate_version=row.version,
    )


async def _move(
    session: AsyncSession,
    by: uuid.UUID | None,
    row: AssetDisposalRequest,
    target: DisposalRequestStatus,
    *,
    source: Source,
) -> None:
    """One step of the request: status, version, event and the asset's history line."""
    current = DisposalRequestStatus(row.status)
    if not policy.can_move(current, target):
        raise Conflict(
            code="asset_disposal_request_closed", params={"status": current.value}
        )  # the screen labels the status (asset_disposal_request_status.<code>)
    row.status = target.value
    row.version += 1
    row.updated_by = by
    row.updated_at = datetime.now(UTC)
    await session.flush()
    await _emit(session, row)
    await _history(session, row.asset_id, current, target, kind="child_changed", source=source)


async def _components_count(session: AsyncSession, asset: Asset) -> int:
    return len(
        list(
            await session.scalars(
                select(Asset.id).where(
                    Asset.parent_asset_id == asset.id, Asset.deleted_at.is_(None)
                )
            )
        )
    )


async def _open_of(
    session: AsyncSession, asset_id: uuid.UUID, *, lock: bool = False
) -> list[AssetDisposalRequest]:
    statement = select(AssetDisposalRequest).where(
        AssetDisposalRequest.asset_id == asset_id,
        AssetDisposalRequest.status.in_([s.value for s in policy.OPEN_STATUSES]),
        AssetDisposalRequest.deleted_at.is_(None),
    )
    if lock:
        statement = statement.with_for_update()
    return list(await session.scalars(statement))


async def _guards(session: AsyncSession, asset_id: uuid.UUID) -> None:
    from app.modules.assets.service.disposals import _GUARDS  # noqa: PLC0415 - disposals imports this module

    for guard in _GUARDS:
        code = await guard(session, asset_id)
        if code is not None:
            raise Conflict(code=code)


async def raise_request(
    session: AsyncSession,
    subject: Subject,
    asset_id: uuid.UUID,
    values: Mapping[str, Any],
    *,
    source: Source,
) -> AssetDisposalRequest:
    """Ask to dispose of an asset (assets.manage; a D-157 technician never). The asset unchanged.

    The same checks as the disposal itself, now: the record's fields, the base currency (D-253),
    the life cycle's way into disposed, what still holds the asset (guards), the components
    question. One open request per asset. Opens the approval round (none registered: refused).
    """
    from app.modules.assets.service import moves  # noqa: PLC0415 - moves imports this module
    from app.modules.assets.service.disposals import _disposed_state  # noqa: PLC0415 - likewise

    _require(subject, MANAGE)
    asset = await _visible(session, subject, asset_id, permission=MANAGE)  # locked
    if await session.scalar(select(AssetDisposal.id).where(AssetDisposal.asset_id == asset.id)):
        raise Conflict(code="asset_already_disposed")
    settings = await _settings_row(session)
    if settings is None or not await applies_to(session, asset):
        raise Conflict(code="asset_disposal_approval_not_required")
    if await _open_of(session, asset.id, lock=True):
        raise Conflict(code="asset_disposal_request_open")
    disposed_on: date | None = values.get("disposed_on")
    currency: str | None = values.get("currency")
    problems: list[Problem] = disposal_problems(
        disposed_on=disposed_on,
        today=system_clock.now().date(),
        method=values.get("method"),
        reason=values.get("reason"),
        cost=values.get("cost"),
        currency=currency,
    )
    if not any(p.field == "currency" for p in problems):
        problems += await currency_problems(session, {"currency": currency})
    _refuse(problems)
    target = await _disposed_state(session)
    if target.id not in {m.to_state_id for m in await moves._moves(session, asset)}:  # noqa: SLF001 - the module's own life cycle lookup
        raise Conflict(code="asset_move_not_allowed", params={"allowed": 0})
    await _guards(session, asset.id)
    components: str | None = values.get("components")
    count = await _components_count(session, asset)
    if count and components is None:
        raise Conflict(code="asset_has_components", params={"count": count})
    plan = await plan_for(session, settings, asset)
    # The asset's previous request, closed (one open at most): its status is the history line's
    # "from", so the page can say "requested again" (lane C's #1134 wording).
    earlier = await session.scalar(
        select(AssetDisposalRequest.status)
        .where(AssetDisposalRequest.asset_id == asset.id, AssetDisposalRequest.deleted_at.is_(None))
        .order_by(AssetDisposalRequest.created_at.desc(), AssetDisposalRequest.id.desc())
        .limit(1)
    )
    cost = values.get("cost")
    row = AssetDisposalRequest(
        id=new_id(),
        tenant_id=asset.tenant_id,
        asset_id=asset.id,
        status=DisposalRequestStatus.PENDING.value,
        requester_id=subject.user_id,
        disposed_on=disposed_on,
        method=values["method"],
        reason=str(values["reason"]).strip(),
        cost=None if cost is None else Decimal(str(cost)),
        currency=currency,
        components=components if count else None,
        created_by=subject.user_id,
        updated_by=subject.user_id,
    )
    session.add(row)
    await session.flush()
    row.round = await approval_engine().request(
        session, subject.user_id, _subject(asset, row), plan
    )
    await session.flush()
    await _emit(session, row)
    await _history(
        session,
        asset.id,
        None if earlier is None else DisposalRequestStatus(earlier),
        DisposalRequestStatus.PENDING,
        kind="child_added",
        source=source,
    )
    return row


async def _locked(
    session: AsyncSession, asset_id: uuid.UUID, request_id: uuid.UUID
) -> AssetDisposalRequest:
    row = await session.scalar(
        select(AssetDisposalRequest)
        .where(
            AssetDisposalRequest.id == request_id,
            AssetDisposalRequest.asset_id == asset_id,
            AssetDisposalRequest.deleted_at.is_(None),
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound(code="asset_disposal_request_not_found")
    return row


async def _fresh(session: AsyncSession, row: AssetDisposalRequest, expected_version: int) -> None:
    if row.version != expected_version:
        raise await stale_version(
            session,
            row,
            expected_version=expected_version,
            record_type=REQUEST_RECORD,
            record_id=row.id,
        )


async def _cancel_round(
    session: AsyncSession, by: uuid.UUID | None, row: AssetDisposalRequest
) -> None:
    """A pending request's open approval ends (its inbox rows close)."""
    engine = approval_engine_or_none()
    asset = await session.get(Asset, row.asset_id)
    if engine is not None and asset is not None:
        await engine.cancel(session, by, _subject(asset, row))


async def withdraw(  # noqa: PLR0913 - the asset, the request, If-Match and the source
    session: AsyncSession,
    subject: Subject,
    asset_id: uuid.UUID,
    request_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
) -> AssetDisposalRequest:
    """Withdraw a pending or approved request (assets.manage). A pending round is cancelled."""
    _require(subject, MANAGE)
    await _visible(session, subject, asset_id, permission=MANAGE)
    row = await _locked(session, asset_id, request_id)
    await _fresh(session, row, expected_version)
    was_pending = row.status == DisposalRequestStatus.PENDING
    await _move(session, subject.user_id, row, DisposalRequestStatus.WITHDRAWN, source=source)
    if was_pending:
        await _cancel_round(session, subject.user_id, row)
    return row


@dataclass(frozen=True, slots=True)
class Completed:
    """What `complete` did: the request, the disposed asset and its record.

    `still_required`: whether the setting still asked for approval at that moment (False:
    disposed as approved anyway, and the audit entry says so).
    """

    request: AssetDisposalRequest
    asset: Asset
    disposal: AssetDisposal
    still_required: bool


async def complete(  # noqa: PLR0913 - the asset, the request, If-Match and the source
    session: AsyncSession,
    subject: Subject,
    asset_id: uuid.UUID,
    request_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
) -> Completed:
    """Dispose of the asset with the approved values, locked (assets.manage; If-Match on it).

    Through `dispose_asset`, so the life cycle, the guards and the components are checked again
    now; `approved_by` is the final approver. The setting off, or the asset's type out of scope,
    since the approval: disposed as approved all the same (lane A's item 4), and said so.
    """
    from app.modules.assets.service.disposals import dispose_asset  # noqa: PLC0415 - disposals imports this module

    _require(subject, MANAGE)
    asset = await _visible(session, subject, asset_id, permission=MANAGE)
    row = await _locked(session, asset_id, request_id)
    await _fresh(session, row, expected_version)
    if row.status != DisposalRequestStatus.APPROVED:
        raise Conflict(code="asset_disposal_request_not_approved", params={"status": row.status})
    still_required = await applies_to(session, asset)
    moved, record = await dispose_asset(
        session,
        subject,
        asset.id,
        {
            "disposed_on": row.disposed_on,
            "method": row.method,
            "reason": row.reason,
            "cost": row.cost,
            "currency": row.currency,
            "approved_by": row.decided_by,
            "components": row.components,
        },
        expected_version=asset.version,
        source=source,
        approval=row,
    )
    row.disposal_id = record.id
    await _move(session, subject.user_id, row, DisposalRequestStatus.COMPLETED, source=source)
    return Completed(request=row, asset=moved, disposal=record, still_required=still_required)


async def void_open(
    session: AsyncSession,
    by: uuid.UUID | None,
    asset_id: uuid.UUID,
    *,
    source: Source,
    keep: AssetDisposalRequest | None = None,
) -> None:
    """The asset was disposed another way, trashed or restored: its open request no longer applies.

    `keep`: the request being carried out (never voided by its own disposal).
    """
    for row in await _open_of(session, asset_id, lock=True):
        if keep is not None and row.id == keep.id:
            continue
        was_pending = row.status == DisposalRequestStatus.PENDING
        await _move(session, by, row, DisposalRequestStatus.VOIDED, source=source)
        if was_pending:
            await _cancel_round(session, by, row)


# --- the decision, back by event ----------------------------------------------------------------


def _decider(envelope: EventEnvelope) -> uuid.UUID | None:
    """Who made the deciding decision: the event's actor when a person (the last approver).

    The engine writes the decided event in the deciding person's transaction, so its actor is
    the approver (or administrator) whose decision completed the round.
    """
    if envelope.actor.type == "user":
        try:
            return uuid.UUID(envelope.actor.id)
        except ValueError:
            return None
    return None


async def on_decided(envelope: EventEnvelope, session: AsyncSession | None) -> None:
    """Move the request to approved or rejected; only for its current round, while pending."""
    assert session is not None  # noqa: S101 - transactional consumer
    payload = envelope.payload
    if payload.get("subject_kind") != KIND:
        return
    target = _OUTCOMES.get(str(payload.get("outcome")))
    if target is None:  # canceled: the request's own withdraw or void caused it
        return
    row = await session.scalar(
        select(AssetDisposalRequest)
        .where(
            AssetDisposalRequest.id == uuid.UUID(str(payload["subject_id"])),
            AssetDisposalRequest.deleted_at.is_(None),
        )
        .with_for_update()
    )
    if (
        row is None
        or row.status != DisposalRequestStatus.PENDING
        or row.round != int(payload.get("round", -1))
    ):
        return  # a replay, an older round, or a request no longer waiting: nothing changes
    decider = _decider(envelope)
    if decider is not None and decider not in await active_user_ids(session, [decider]):
        decider = None  # never a dangling reference (users are tenant rows)
    if decider is None and target is DisposalRequestStatus.APPROVED:
        approvers = await approval_engine().approvers_of(session, KIND, row.id)
        decider = next(iter(approvers)) if len(approvers) == 1 else None
    row.decided_by = decider
    row.decided_at = envelope.occurred_at
    await _move(session, None, row, target, source="system")


# --- reading: the asset's card -----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ApproverView:
    """One person on a stage (None: the approval administrators hold it)."""

    person_id: uuid.UUID | None
    on_behalf_of_id: uuid.UUID | None
    state: str  # pending | approved | rejected | closed | waiting (a planned stage)
    decided_at: datetime | None


@dataclass(frozen=True, slots=True)
class StageView:
    """A stage of the latest round: done, current, waiting, approved, rejected or closed."""

    number: int
    rule: str
    state: str
    approvers: tuple[ApproverView, ...]


@dataclass(frozen=True, slots=True)
class MineView:
    """The viewer's own decidable row: what Approve sends."""

    approval_id: uuid.UUID
    version: int
    comments_required: bool
    on_behalf_of_id: uuid.UUID | None


@dataclass(frozen=True, slots=True)
class RequestView:
    """The asset's latest request for its page, with the approval round and names (rule d)."""

    request: AssetDisposalRequest | None  # None: the asset has had no request
    # Whether disposing of it needs an approved request now (the page's "Request disposal").
    approval_required: bool
    # D-257: whether disposing of it needs a data-wipe record first (its type stores data, now).
    wipe_required: bool
    cost_hidden: bool  # the viewer lacks assets.view_financials (D-157/D-164)
    stages: tuple[StageView, ...]
    mine: MineView | None
    names: Mapping[str, str]


def _stage_state(number: int, top: int, status: str) -> str:
    if number < top:
        return "done"
    if status == DisposalRequestStatus.PENDING:
        return "current"
    if status == DisposalRequestStatus.REJECTED:
        return "rejected"
    if status in (DisposalRequestStatus.APPROVED, DisposalRequestStatus.COMPLETED):
        return "approved"
    return "closed"  # withdrawn or voided


def _stages(found: ApprovalRound | None, status: str) -> tuple[StageView, ...]:
    if found is None:
        return ()
    top = max((r.stage for r in found.rows), default=0)
    stages: list[StageView] = []
    for number in sorted({r.stage for r in found.rows}):
        on_stage = [r for r in found.rows if r.stage == number]
        stages.append(
            StageView(
                number=number,
                rule=on_stage[0].rule,
                state=_stage_state(number, top, status),
                approvers=tuple(
                    ApproverView(r.approver_id, r.on_behalf_of_id, r.state, r.decided_at)
                    for r in on_stage
                ),
            )
        )
    if status == DisposalRequestStatus.PENDING:
        for offset, planned in enumerate(found.planned, start=1):
            stages.append(
                StageView(
                    number=top + offset,
                    rule=planned.rule,
                    state="waiting",
                    approvers=tuple(
                        ApproverView(p, None, "waiting", None) for p in planned.approvers
                    ),
                )
            )
    return tuple(stages)


async def current_request(
    session: AsyncSession, subject: Subject, asset_id: uuid.UUID
) -> RequestView:
    """The asset's latest request (any status) with its round, for whoever may see the asset.

    The cost and currency only with assets.view_financials (`cost_hidden` otherwise). People as
    display names (`names`); never an approver's comment. With no request yet, `request` is None
    and `approval_required` still says whether Dispose would ask for one (no 404: the page reads
    it before the first click).
    """
    asset = await _visible(session, subject, asset_id)
    required = await applies_to(session, asset)
    wipe = await wipe_required(session, asset)
    row = await session.scalar(
        select(AssetDisposalRequest)
        .where(AssetDisposalRequest.asset_id == asset_id, AssetDisposalRequest.deleted_at.is_(None))
        .order_by(AssetDisposalRequest.created_at.desc(), AssetDisposalRequest.id.desc())
        .limit(1)
    )
    if row is None:
        return RequestView(
            request=None,
            approval_required=required,
            wipe_required=wipe,
            cost_hidden=not subject.holds(VIEW_FINANCIALS),
            stages=(),
            mine=None,
            names={},
        )
    engine = approval_engine_or_none()
    found = (
        None
        if engine is None or row.round == 0
        else await engine.round_of(session, KIND, row.id, subject)
    )
    stages = _stages(found, row.status)
    people = {
        str(p)
        for s in stages
        for a in s.approvers
        for p in (a.person_id, a.on_behalf_of_id)
        if p is not None
    } | {str(p) for p in (row.requester_id, row.decided_by) if p is not None}
    names = await user_names(session, sorted(people))
    mine = None if found is None or row.status != DisposalRequestStatus.PENDING else found.mine
    return RequestView(
        request=row,
        approval_required=required,
        wipe_required=wipe,
        cost_hidden=not subject.holds(VIEW_FINANCIALS),
        stages=stages,
        mine=None
        if mine is None
        else MineView(mine.approval_id, mine.version, mine.comments_required, mine.on_behalf_of_id),
        names={k: v for k, v in names.items() if v},
    )


# --- the approvals inbox's summary --------------------------------------------------------------


async def summaries(
    session: AsyncSession, viewer: object, ids: Sequence[uuid.UUID]
) -> Mapping[uuid.UUID, ApprovalSummaryOut]:
    """For the viewer's own approval rows (the engine's contract).

    The cost only with assets.view_financials (lane A's item 5; D-157/D-164): otherwise no amount
    at all.
    """
    money = isinstance(viewer, Subject) and viewer.holds(VIEW_FINANCIALS)
    rows = (
        await session.execute(
            select(AssetDisposalRequest, Asset)
            .join(Asset, Asset.id == AssetDisposalRequest.asset_id)
            .where(AssetDisposalRequest.id.in_(list(ids)))
        )
    ).all()
    found: dict[uuid.UUID, ApprovalSummaryOut] = {}
    for row, asset in rows:
        title = asset.name if not asset.tag else f"{asset.name} ({asset.tag})"
        found[row.id] = ApprovalSummaryOut(
            title=title,
            icon="asset",
            console_link=f"/assets/{asset.id}",
            amount=str(row.cost) if money and row.cost is not None else None,
            currency=row.currency if money and row.cost is not None else None,
            lines=(
                SummaryLineOut("assets.disposal_summary.reason", {"reason": row.reason}),
                SummaryLineOut(f"assets.disposal_summary.method.{row.method}"),
            ),
        )
    return found


def register() -> None:
    """The disposal kind: money (never self-approved), its refusal audit, its summary."""
    approval_kind(KIND, money=True, audit_action=OWN_SIDE_AUDIT, summaries=summaries)


# --- the setting (admins) ----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ApprovalSettings:
    """The disposal approval setting as its admin screen shows it."""

    mode: DisposalApprovalMode
    stages: tuple[DisposalStage, ...]
    owner_first: bool
    product_type_ids: tuple[uuid.UUID, ...]
    version: int  # the asset settings' version (one If-Match for every asset setting)


async def _settings_of(session: AsyncSession, row: AssetSettings) -> ApprovalSettings:
    return ApprovalSettings(
        mode=DisposalApprovalMode(row.disposal_approval_mode),
        stages=policy.stages_of(row.disposal_approval_stages),
        owner_first=row.disposal_approval_owner_first,
        product_type_ids=tuple(sorted(await _listed_types(session))),
        version=row.version,
    )


async def get_approval_settings(session: AsyncSession) -> ApprovalSettings:
    """The tenant's disposal approval setting (off until an admin changes it)."""
    return await _settings_of(session, await catalogue.get_settings(session))


async def _type_problems(session: AsyncSession, ids: Sequence[uuid.UUID]) -> list[Problem]:
    if not ids:
        return []
    live = set(
        await session.scalars(
            select(AssetProductType.id).where(
                AssetProductType.id.in_(list(ids)), AssetProductType.deleted_at.is_(None)
            )
        )
    )
    return [Problem("product_type_ids", "invalid_choice")] if set(ids) - live else []


async def update_approval_settings(
    session: AsyncSession,
    subject: Subject,
    values: Mapping[str, Any],
    *,
    expected_version: int,
    source: Source,
) -> ApprovalSettings:
    """Change the setting (config.assets; If-Match on the asset settings' version).

    Open requests keep the stages they were raised with; one already approved still disposes
    as approved if the setting is turned off afterwards (lane A's item 4).
    """
    catalogue.require_configure(subject)
    await catalogue.ensure_defaults(session)
    row = await session.scalar(select(AssetSettings).with_for_update())
    assert row is not None  # noqa: S101 - ensure_defaults made it
    await catalogue._fresh(session, row, expected_version, "asset_settings")  # noqa: SLF001 - the module's own If-Match helper
    mode = DisposalApprovalMode(values.get("mode", row.disposal_approval_mode))
    stages = (
        policy.stages_of(values["stages"])
        if "stages" in values
        else policy.stages_of(row.disposal_approval_stages)
    )
    before = await _listed_types(session)
    wanted = (
        tuple(dict.fromkeys(uuid.UUID(str(t)) for t in values["product_type_ids"]))
        if "product_type_ids" in values
        else tuple(sorted(before))
    )
    problems = policy.settings_problems(mode, stages, wanted)
    problems += await _type_problems(session, wanted)
    catalogue._refuse(problems)  # noqa: SLF001 - field errors as the settings screen reads them
    changes = catalogue._apply(  # noqa: SLF001 - the settings' own change list
        row,
        {
            "disposal_approval_mode": mode.value,
            "disposal_approval_stages": policy.stages_json(stages),
            "disposal_approval_owner_first": bool(
                values.get("owner_first", row.disposal_approval_owner_first)
            ),
        },
    )
    if set(wanted) != before:
        changes.append(
            Change(
                "disposal_approval_product_type_ids",
                sorted(str(t) for t in before),
                sorted(str(t) for t in wanted),
            )
        )
        if before - set(wanted):
            await session.execute(
                delete(AssetDisposalApprovalType).where(
                    AssetDisposalApprovalType.product_type_id.in_(list(before - set(wanted)))
                )
            )
        session.add_all(
            AssetDisposalApprovalType(
                tenant_id=row.tenant_id, product_type_id=t, created_by=subject.user_id
            )
            for t in wanted
            if t not in before
        )
    if changes:
        await catalogue._saved(  # noqa: SLF001 - one save of the settings: history, version, event
            session, subject, row, changes, kind="settings", action="updated", source=source
        )
    return await _settings_of(session, row)
