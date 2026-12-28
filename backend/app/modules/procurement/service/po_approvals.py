"""Purchase order approvals with limits (WP-065 B2; ADR-060; D-223).

- **Routing at submit** (`plan_for`): the admins' bands in the order's currency pick the stages
  by its total (domain/approval_limits.py). No limits at all, or a total below every band: the
  order is approved at once, as before B2. Limits, but none in its currency, or a total in no
  band: refused, labelled (money fails closed: the coordinator's condition 1). A stage's people
  are resolved NOW (people as named, groups' active members, roles' active holders) and handed to
  the engine, so later changes to the limits, groups or roles never re-route or approve an
  open round (condition 3). A stage that resolves to nobody is refused, never skipped.
- **The engine** (work_items, registered through approvals_port; none: refused) runs the stages
  with every money rule (the requester, or anyone deciding for them, never approves).
- **Back by event:** `work_items.approval.decided` (kind purchase_order) moves the order:
  approved → approved, rejected → rejected (reopen → draft, or cancel); a cancel is the order's
  own withdraw or cancel, ignored. Applied only to the round the order is in, while it is
  pending (an older round's late event, or a replay, changes nothing).
- **Change after approval** (condition 2): an order is editable only as a draft
  (`purchase_order_not_editable`), so any money change on a pending or approved order is
  refused; it goes back to draft (withdraw, or reopen after a rejection) and is resubmitted, a new
  round.
- **The inbox summary** (ADR-060 §6): title, a cart icon, the order's page, its total and currency
  (the engine asks only for the viewer's own approval rows, pending or decided by them: D-184,
  D-189), the vendor and the needed-by date (an ISO date in `date`, formatted per reader).
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SESSION_TENANT_KEY
from app.core.errors import Conflict, FieldError, NotFound, PermissionDenied, ValidationFailed
from app.modules.identity_access import Subject, role_member_ids, user_names
from app.modules.organization import active_groups, users_in_groups
from app.modules.procurement.domain import approval_limits as limits
from app.modules.procurement.domain.purchase_orders import PoStatus
from app.modules.procurement.events import ApprovalLimitsChanged
from app.modules.procurement.infra.models import PoApprovalLimit, PurchaseOrder
from app.modules.procurement.service import approvals_port
from app.modules.procurement.service.approvals_port import (
    ApprovalRequestSubject,
    ApprovalStagePlan,
    ApprovalSummaryOut,
    SummaryLineOut,
)
from app.modules.procurement.service.vendors import vendor_names
from app.shared.events import EventEnvelope, record_event
from app.shared.history import Change, ChangeKind, FieldChange, Source, record_changes
from app.shared.history.conflicts import stale_version
from app.shared.ids import new_id

KIND = "purchase_order"
OWN_SIDE_AUDIT = "purchase_order.approval_own_side"
CONFIGURE = "purchase_orders.configure"  # D-234's right: the tenant's purchasing settings
RECORD_TYPE = "po_approval_limit"


# --- routing at submit -------------------------------------------------------------------------


def _band(row: PoApprovalLimit) -> limits.Band:
    return limits.Band(
        id=row.id,
        position=row.position,
        currency=row.currency,
        min_total=row.min_total,
        max_total=row.max_total,
        stages=limits.stages_of(row.stages),
    )


async def _bands(session: AsyncSession) -> list[limits.Band]:
    rows = await session.scalars(
        select(PoApprovalLimit)
        .where(PoApprovalLimit.deleted_at.is_(None))
        .order_by(PoApprovalLimit.currency, PoApprovalLimit.position, PoApprovalLimit.id)
    )
    return [_band(r) for r in rows]


async def _people(session: AsyncSession, stage: limits.Stage) -> tuple[uuid.UUID, ...]:
    """The stage's people now: named people, groups' active members, roles' active holders."""
    found: list[uuid.UUID] = [a.id for a in stage.approvers if a.kind is limits.ApproverKind.PERSON]
    groups = frozenset(a.id for a in stage.approvers if a.kind is limits.ApproverKind.GROUP)
    if groups:
        found += list(await session.scalars(users_in_groups(await active_groups(session, groups))))
    roles = [a.id for a in stage.approvers if a.kind is limits.ApproverKind.ROLE]
    if roles:
        for members in (await role_member_ids(session, roles)).values():
            found += sorted(members)
    return tuple(dict.fromkeys(found))  # each once, in order


# purchase_orders.RECORD_TYPE (that module imports this one).
ORDER_RECORD = "purchase_order"
# A save that only moves the status or deletes/restores changes nothing an approver judges.
_NOT_AN_EDIT = ("status", "deleted")


async def _editors(session: AsyncSession, row: PurchaseOrder) -> set[uuid.UUID]:
    """Everyone who changed the order's content (its lines, prices, tax ...): field history."""
    actors = await session.scalars(
        select(FieldChange.actor_id)
        .where(
            FieldChange.record_type == ORDER_RECORD,
            FieldChange.record_id == row.id,
            FieldChange.actor_type == "user",
            FieldChange.actor_id.is_not(None),
            FieldChange.field.not_in(_NOT_AN_EDIT),
        )
        .distinct()
    )
    return {uuid.UUID(a) for a in actors if a is not None}


async def _own_side(
    session: AsyncSession, row: PurchaseOrder, submitter_id: uuid.UUID
) -> frozenset[uuid.UUID]:
    """Who never approves the order (ADR-060 §5).

    Its requester, who raised it, who submits it, and anyone who edited it (the coordinator,
    #1018: whoever shaped the money doesn't approve it).
    """
    named = {p for p in (row.requester_id, row.created_by, submitter_id) if p is not None}
    return frozenset(named | await _editors(session, row))


async def plan_for(
    session: AsyncSession, row: PurchaseOrder, submitter_id: uuid.UUID
) -> list[ApprovalStagePlan] | None:
    """The order's stages, people resolved; None: approved at once. Refused when it can't route.

    The order's own side (requester, raiser, submitter) is left out of every stage, so a stage
    only they could decide is refused (approval_limits_stage_empty), never approved by them.
    """
    own = await _own_side(session, row, submitter_id)
    chosen = limits.route(await _bands(session), row.total, row.currency)
    if isinstance(chosen, limits.NoBand):
        raise Conflict(code=chosen.value, params={"currency": row.currency})
    if chosen is None:
        return None
    plan: list[ApprovalStagePlan] = []
    for number, stage in enumerate(chosen.stages, start=1):
        people = tuple(p for p in await _people(session, stage) if p not in own)
        if not people:  # never skipped: a stage nobody can decide is refused at submit
            raise Conflict(code="approval_limits_stage_empty", params={"stage": number})
        plan.append(ApprovalStagePlan(approvers=people, rule=stage.rule.value))
    return plan


def _subject(row: PurchaseOrder, submitter_id: uuid.UUID | None = None) -> ApprovalRequestSubject:
    # The submitter, when not the requester, is the engine's "for" side too: the engine then
    # refuses them and anyone deciding for them (a delegate) at decision time (lane A's review).
    for_id = submitter_id if submitter_id != row.requester_id else None
    return ApprovalRequestSubject(
        kind=KIND,
        id=row.id,
        title=row.title,
        display_id=row.display_id,
        requester_id=row.requester_id,
        for_id=for_id,
    )


async def request(
    session: AsyncSession, subject: Subject, row: PurchaseOrder, plan: Sequence[ApprovalStagePlan]
) -> None:
    """Open the approval (the engine; none registered: refused). The order keeps its round."""
    row.approval_round = await approvals_port.engine().request(
        session, subject.user_id, _subject(row, subject.user_id), plan
    )


async def cancel(session: AsyncSession, subject: Subject | None, row: PurchaseOrder) -> None:
    """The order left pending approval (withdrawn, canceled): its open approval ends."""
    found = approvals_port.engine_or_none()
    if found is not None:
        await found.cancel(session, None if subject is None else subject.user_id, _subject(row))


# --- the decision, back by event ----------------------------------------------------------------

DECIDED = "work_items.approval.decided"
OUTCOME_STATUS = {"approved": PoStatus.APPROVED, "rejected": PoStatus.REJECTED}


async def on_decided(envelope: EventEnvelope, session: AsyncSession | None) -> None:
    """Move the order to approved or rejected; only for its current round, while pending."""
    assert session is not None  # noqa: S101 - transactional consumer
    payload = envelope.payload
    if payload.get("subject_kind") != KIND:
        return
    target = OUTCOME_STATUS.get(str(payload.get("outcome")))
    if target is None:  # canceled: the order's own withdraw or cancel caused it
        return
    row = await session.scalar(
        select(PurchaseOrder)
        .where(
            PurchaseOrder.id == uuid.UUID(str(payload["subject_id"])),
            PurchaseOrder.deleted_at.is_(None),
        )
        .with_for_update()
    )
    if (
        row is None
        or row.status != PoStatus.PENDING_APPROVAL
        or row.approval_round != int(payload.get("round", -1))
    ):
        return  # a replay, an older round, or an order no longer waiting: nothing changes
    from app.modules.procurement.service import purchase_orders as orders  # noqa: PLC0415 - no import cycle

    await orders.move_by_system(session, row, target)


# --- the approvals inbox's summary --------------------------------------------------------------


async def summaries(
    session: AsyncSession, viewer: object, ids: Sequence[uuid.UUID]
) -> Mapping[uuid.UUID, ApprovalSummaryOut]:
    """For the viewer's own approval rows only (the engine's contract: D-184/D-189 amounts)."""
    del viewer  # the engine only asks for the viewer's own rows, pending or decided by them
    rows = list(await session.scalars(select(PurchaseOrder).where(PurchaseOrder.id.in_(list(ids)))))
    names = await vendor_names(session, [r.vendor_id for r in rows if r.vendor_id is not None])
    found: dict[uuid.UUID, ApprovalSummaryOut] = {}
    for row in rows:
        vendor = names.get(str(row.vendor_id), "")
        lines = [SummaryLineOut("procurement.approval_summary.vendor", {"vendor": vendor})]
        if row.needed_by is not None:
            lines.append(
                SummaryLineOut(
                    "procurement.approval_summary.needed_by", {"date": row.needed_by.isoformat()}
                )
            )
        found[row.id] = ApprovalSummaryOut(
            title=row.title,
            icon="cart",
            console_link=f"/purchasing/orders/{row.id}",
            amount=str(row.total),
            currency=row.currency,
            lines=tuple(lines),
        )
    return found


def register() -> None:
    """The purchase order kind: money (never self-approved), its refusal audit, its summary."""
    approvals_port.approval_kind(KIND, money=True, audit_action=OWN_SIDE_AUDIT, summaries=summaries)


# --- the limits (admins) ------------------------------------------------------------------------


def _require(subject: Subject) -> None:
    if not subject.holds(CONFIGURE):
        raise PermissionDenied(params={"permission": CONFIGURE})


def _refuse(found: list[tuple[str, str]]) -> None:
    if found:
        raise ValidationFailed(
            errors=[
                FieldError(field=f, code=c, message_key=f"errors.field.{c}", params={})
                for f, c in found
            ]
        )


async def list_limits(session: AsyncSession, subject: Subject) -> list[PoApprovalLimit]:
    """Every band, by currency then position (purchase_orders.configure)."""
    _require(subject)
    return list(
        await session.scalars(
            select(PoApprovalLimit)
            .where(PoApprovalLimit.deleted_at.is_(None))
            .order_by(PoApprovalLimit.currency, PoApprovalLimit.position, PoApprovalLimit.id)
        )
    )


def _clean(values: Mapping[str, Any]) -> tuple[dict[str, Any], list[tuple[str, str]]]:
    data: dict[str, Any] = {}
    found: list[tuple[str, str]] = []
    currency = str(values.get("currency", "")).upper()
    if len(currency) != 3 or not currency.isalpha():  # noqa: PLR2004 - ISO 4217
        found.append(("currency", "invalid_currency"))
    data["currency"] = currency
    data["min_total"] = Decimal(str(values["min_total"])).quantize(Decimal("0.01"))
    high = values.get("max_total")
    data["max_total"] = None if high is None else Decimal(str(high)).quantize(Decimal("0.01"))
    stages = limits.stages_of(values.get("stages") or [])
    found += limits.band_problems(data["min_total"], data["max_total"], stages)
    data["stages"] = limits.stages_json(stages)
    return data, found


async def _check_overlap(session: AsyncSession, changed: limits.Band) -> None:
    others = [b for b in await _bands(session) if b.id != changed.id]
    if limits.overlaps([*others, changed]):
        raise Conflict(code="approval_limit_overlap", params={"currency": changed.currency})


async def _saved(
    session: AsyncSession,
    row: PoApprovalLimit,
    changes: list[Change],
    *,
    kind: ChangeKind,
    source: Source,
) -> None:
    await session.flush()
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=row.id,
        version=row.version,
        kind=kind,
        changes=changes,
        source=source,
    )
    await record_event(
        session,
        ApprovalLimitsChanged(limit_id=row.id, changed_fields=sorted({c.field for c in changes})),
        aggregate_id=row.id,
        aggregate_version=row.version,
    )


async def create_limit(
    session: AsyncSession, subject: Subject, values: Mapping[str, Any], *, source: Source
) -> PoApprovalLimit:
    """A new band at the end of its currency's list (purchase_orders.configure)."""
    _require(subject)
    data, found = _clean(values)
    _refuse(found)
    last = await session.scalar(
        select(func.max(PoApprovalLimit.position)).where(
            PoApprovalLimit.currency == data["currency"], PoApprovalLimit.deleted_at.is_(None)
        )
    )
    row = PoApprovalLimit(
        id=new_id(),
        tenant_id=session.info[SESSION_TENANT_KEY].tenant_id,
        position=(last or 0) + 1,
        created_by=subject.user_id,
        updated_by=subject.user_id,
        **data,
    )
    await _check_overlap(session, _band(row))
    session.add(row)
    await _saved(
        session,
        row,
        [Change(k, None, str(v) if isinstance(v, Decimal) else v) for k, v in data.items()],
        kind="created",
        source=source,
    )
    return row


async def _locked(session: AsyncSession, limit_id: uuid.UUID) -> PoApprovalLimit:
    row = await session.scalar(
        select(PoApprovalLimit)
        .where(PoApprovalLimit.id == limit_id, PoApprovalLimit.deleted_at.is_(None))
        .with_for_update()
    )
    if row is None:
        raise NotFound(code="approval_limit_not_found")
    return row


async def update_limit(  # noqa: PLR0913 - the band, its values, If-Match and the source
    session: AsyncSession,
    subject: Subject,
    limit_id: uuid.UUID,
    values: Mapping[str, Any],
    *,
    expected_version: int,
    source: Source,
) -> PoApprovalLimit:
    """Change a band (If-Match). Open rounds keep the stages they were submitted with."""
    _require(subject)
    row = await _locked(session, limit_id)
    if row.version != expected_version:
        raise await stale_version(
            session,
            row,
            expected_version=expected_version,
            record_type=RECORD_TYPE,
            record_id=row.id,
        )
    data, found = _clean({**_current(row), **values})
    _refuse(found)
    changes = [
        Change(k, _history(getattr(row, k)), _history(v))
        for k, v in data.items()
        if getattr(row, k) != v
    ]
    if not changes:
        return row
    for k, v in data.items():
        setattr(row, k, v)
    await _check_overlap(session, _band(row))
    row.version += 1
    row.updated_by = subject.user_id
    row.updated_at = datetime.now(UTC)
    await _saved(session, row, changes, kind="updated", source=source)
    return row


async def delete_limit(
    session: AsyncSession,
    subject: Subject,
    limit_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
) -> None:
    """Remove a band (If-Match). Open rounds keep their stages."""
    _require(subject)
    row = await _locked(session, limit_id)
    if row.version != expected_version:
        raise await stale_version(
            session,
            row,
            expected_version=expected_version,
            record_type=RECORD_TYPE,
            record_id=row.id,
        )
    row.deleted_at = datetime.now(UTC)
    row.version += 1
    await _saved(
        session,
        row,
        [Change("deleted_at", None, row.deleted_at.isoformat())],
        kind="deleted",
        source=source,
    )


def _current(row: PoApprovalLimit) -> dict[str, Any]:
    return {
        "currency": row.currency,
        "min_total": row.min_total,
        "max_total": row.max_total,
        "stages": row.stages,
    }


def _history(value: Any) -> Any:  # noqa: ANN401 - a JSON-ready value for the history
    return str(value) if isinstance(value, Decimal) else value


# --- the order's approval, as its page shows it (B2-UI) -----------------------------------------


@dataclass(frozen=True, slots=True)
class ApproverView:
    """One person on a stage: who, for whom (a delegate's row), and where their row stands."""

    person_id: uuid.UUID | None  # None: the approval administrators hold it
    on_behalf_of_id: uuid.UUID | None
    state: str  # pending | approved | rejected | closed (the stage ended without them) | waiting
    decided_at: datetime | None


@dataclass(frozen=True, slots=True)
class StageView:
    """A stage of the latest round: done, current, waiting (planned), approved or rejected."""

    number: int
    rule: str
    state: str
    approvers: tuple[ApproverView, ...]


@dataclass(frozen=True, slots=True)
class MineView:
    """The viewer's own decidable row (an approver, or their delegate): what Approve sends."""

    approval_id: uuid.UUID
    version: int
    comments_required: bool
    on_behalf_of_id: uuid.UUID | None


@dataclass(frozen=True, slots=True)
class OrderApproval:
    """An order's latest approval round for its page: stages, the viewer's row, names."""

    round: int
    stages: tuple[StageView, ...]
    mine: MineView | None
    names: Mapping[str, str]


def _stage_state(number: int, top: int, status: str) -> str:
    """Lower stages are done; the highest opened one follows the order (pending → current)."""
    if number < top:
        return "done"
    if status == PoStatus.PENDING_APPROVAL.value:
        return "current"
    return "rejected" if status == PoStatus.REJECTED.value else "approved"


async def approval_of(session: AsyncSession, subject: Subject, row: PurchaseOrder) -> OrderApproval:
    """The order's latest approval round (B2-UI); empty for one never sent into stages.

    An order approved at once, or still a draft, has no round. The caller has read the order
    (purchase_orders.view, 404 first). People come as display names in `names` (rule d;
    identity_access's names, no users.view needed); a withheld name is left out. Never a
    comment: decisions' text stays with the decision endpoint.
    """
    found = await approvals_port.engine().round_of(session, KIND, row.id, subject)
    if found is None:
        return OrderApproval(round=0, stages=(), mine=None, names={})
    top = max((r.stage for r in found.rows), default=0)
    stages: list[StageView] = []
    for number in sorted({r.stage for r in found.rows}):
        on_stage = [r for r in found.rows if r.stage == number]
        stages.append(
            StageView(
                number=number,
                rule=on_stage[0].rule,
                state=_stage_state(number, top, row.status),
                approvers=tuple(
                    ApproverView(r.approver_id, r.on_behalf_of_id, r.state, r.decided_at)
                    for r in on_stage
                ),
            )
        )
    for offset, planned in enumerate(found.planned, start=1):
        stages.append(
            StageView(
                number=top + offset,
                rule=planned.rule,
                state="waiting",
                approvers=tuple(ApproverView(p, None, "waiting", None) for p in planned.approvers),
            )
        )
    people = {
        str(p)
        for s in stages
        for a in s.approvers
        for p in (a.person_id, a.on_behalf_of_id)
        if p is not None
    }
    names = await user_names(session, sorted(people))
    mine = found.mine
    return OrderApproval(
        round=found.round,
        stages=tuple(stages),
        mine=None
        if mine is None
        else MineView(mine.approval_id, mine.version, mine.comments_required, mine.on_behalf_of_id),
        names={k: v for k, v in names.items() if v},
    )
