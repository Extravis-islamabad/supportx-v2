"""A contract's line items, their entitlements and the work that uses them (WP-065 B6).

REQ-CON-018 (line items) and REQ-CON-009 (contract usage), D-230; the coordinator's 12-24 OK.

- Lines are read with contracts.view; a unit cost, a line total and the lines' total only with
  contracts.view_costs (D-164; AC 018-2). Adding, changing and removing a line, and linking or
  unlinking work, need contracts.edit; a unit cost sent without view_costs is refused (403),
  never dropped. A line is a child of its contract, as a purchase order's lines are: every
  change is made under the CONTRACT's version (If-Match), bumps it, goes in its history (a cost:
  that it changed, never what it was) and sends `contract.changed` (`items_changed`).
- **Use is fed from linked work, never typed** (REQ-CON-009 BETTER): a call-out is a work item
  linked to the line, in the period it was linked; hours are the linked items' worklog minutes
  in the period, through work_items' `worklog_minutes` (a worklog counts whole in the period its
  start falls in). The period (domain/contract_lines.py) is turned into instants in the tenant's
  time zone. Used and remaining are worked out on read.
- A person links only an incident they may see (work_items' `visible_incidents`), and the page
  names linked work only to readers who may see it; others read "restricted".
- At the line's alert percent the owner and the named people are told, once per line and period
  (`alerted_period_start`, set by a conditional UPDATE, so never twice).
- The work item's own link to a contract (REQ-CON-010) is DIBPL item 35, built with B9.
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, tzinfo
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, FieldError, NotFound, PermissionDenied, ValidationFailed
from app.modules.identity_access import Subject
from app.modules.procurement.domain import contract_lines as rules
from app.modules.procurement.domain.contract_lines import EntitlementUnit, LinePeriod, Window
from app.modules.procurement.domain.contracts import ContractStatus
from app.modules.procurement.domain.purchase_orders import CENT
from app.modules.procurement.events import ContractEntitlementLow
from app.modules.procurement.infra.models import Contract, ContractLine, ContractLineUse
from app.modules.procurement.service import contracts as contracts_service
from app.modules.procurement.service import work_port
from app.shared.events import EventEnvelope, record_event
from app.shared.history import Change, Source
from app.shared.ids import new_id

VIEW = contracts_service.VIEW
EDIT = contracts_service.EDIT
VIEW_COSTS = contracts_service.VIEW_COSTS
USES_PER_LINE = 1_000  # linked work items one line shows and counts (a bounded read)
NAMED_BATCH = 1_000  # work_items' visible_incidents takes at most this many IDs a call
_CLOSED = frozenset({ContractStatus.CANCELED, ContractStatus.RENEWED})


@dataclass(frozen=True, slots=True)
class LinkedWork:
    """A work item linked to a line, named only for a reader who may see it."""

    use_id: uuid.UUID
    work_item_id: uuid.UUID
    linked_at: datetime
    display_id: str | None  # None: restricted for this reader
    subject: str | None  # None: restricted, or withheld by field access


@dataclass(frozen=True, slots=True)
class LineView:
    """A line as read: the row, its usage in the current period, and its linked work."""

    line: ContractLine
    window: Window | None
    usage: rules.Usage | None  # None: no entitlement, or outside the term
    work: tuple[LinkedWork, ...]


@dataclass(frozen=True, slots=True)
class LineInput:
    """A line as sent (all of it)."""

    description: str
    quantity: int
    unit_cost: Decimal | None
    period: LinePeriod
    unit: EntitlementUnit
    entitlement: Decimal | None
    alert_percent: int
    cost_sent: bool  # whether unit_cost was in the request (D-164: refused without the right)


def _require(subject: Subject, permission: str) -> None:
    if not subject.holds(permission):
        raise PermissionDenied(params={"permission": permission})


def _error(field_name: str, code: str, **params: Any) -> FieldError:  # noqa: ANN401 - label params
    return FieldError(
        field=f"body.{field_name}", code=code, message_key=f"errors.field.{code}", params=params
    )


_history = contracts_service._history  # noqa: SLF001 - this module's own helper


def _instant(day: date, zone: tzinfo) -> datetime:
    return datetime.combine(day, time.min, tzinfo=zone).astimezone(UTC)


_FAR = datetime(9999, 1, 1, tzinfo=UTC)  # an open-ended window's end, as an instant


async def _usage(  # noqa: PLR0913 - the lines, their work, the contract and the clock
    session: AsyncSession,
    lines: Sequence[ContractLine],
    uses: Mapping[uuid.UUID, list[ContractLineUse]],
    contract: Contract,
    *,
    today: date,
    zone: tzinfo,
) -> dict[uuid.UUID, tuple[Window | None, rules.Usage | None]]:
    """Each line's period and usage, from its linked work (one worklog read for every line)."""
    found: dict[uuid.UUID, tuple[Window | None, rules.Usage | None]] = {}
    hours_items: set[uuid.UUID] = set()
    windows: dict[uuid.UUID, Window | None] = {}
    for line in lines:
        window = rules.window(LinePeriod(line.period), contract.starts_on, contract.ends_on, today)
        windows[line.id] = window
        if window is not None and line.entitlement_unit == EntitlementUnit.HOURS:
            hours_items |= {u.work_item_id for u in uses.get(line.id, [])}
    # Windows differ per line, so minutes are read per distinct window (usually one or two).
    minutes_by_window: dict[tuple[date, date | None], dict[uuid.UUID, int]] = {}
    for line in lines:
        window = windows[line.id]
        unit = EntitlementUnit(line.entitlement_unit)
        if window is None or unit is EntitlementUnit.NONE or line.entitlement is None:
            found[line.id] = (window, None)
            continue
        since = _instant(window.start, zone)
        until = _FAR if window.end is None else _instant(window.end, zone)
        linked = uses.get(line.id, [])
        minutes = 0
        if unit is EntitlementUnit.HOURS and linked:
            key = (window.start, window.end)
            if key not in minutes_by_window:
                minutes_by_window[key] = await work_port.worklog_minutes()(
                    session, sorted(hours_items), since, until
                )
            minutes = sum(minutes_by_window[key].get(u.work_item_id, 0) for u in linked)
        call_outs = sum(1 for u in linked if since <= u.created_at < until)
        found[line.id] = (
            window,
            rules.usage(unit, line.entitlement, call_outs=call_outs, minutes=minutes),
        )
    return found


async def _rows(
    session: AsyncSession, contract_id: uuid.UUID
) -> tuple[list[ContractLine], dict[uuid.UUID, list[ContractLineUse]]]:
    lines = list(
        await session.scalars(
            select(ContractLine)
            .where(ContractLine.contract_id == contract_id, ContractLine.deleted_at.is_(None))
            .order_by(ContractLine.position, ContractLine.id)
        )
    )
    uses: dict[uuid.UUID, list[ContractLineUse]] = {line.id: [] for line in lines}
    if lines:
        for use in await session.scalars(
            select(ContractLineUse)
            .where(
                ContractLineUse.line_id.in_([line.id for line in lines]),
                ContractLineUse.deleted_at.is_(None),
            )
            .order_by(ContractLineUse.created_at, ContractLineUse.id)
        ):
            if len(uses[use.line_id]) < USES_PER_LINE:
                uses[use.line_id].append(use)
    return lines, uses


async def lines_of(
    session: AsyncSession, subject: Subject, contract_id: uuid.UUID
) -> list[LineView]:
    """The contract's lines with their usage now and the work linked to each (contracts.view)."""
    contract = await contracts_service.get_contract(session, subject, contract_id)
    lines, uses = await _rows(session, contract.id)
    zone = await contracts_service.tenant_zone(session)
    today = await contracts_service.tenant_today(session)
    usage = await _usage(session, lines, uses, contract, today=today, zone=zone)
    every = list(dict.fromkeys(u.work_item_id for linked in uses.values() for u in linked))
    named: dict[uuid.UUID, tuple[str, str | None]] = {}
    for start in range(0, len(every), NAMED_BATCH):  # the port takes a bounded list
        named |= await work_port.visible_incidents()(
            session, subject, every[start : start + NAMED_BATCH]
        )
    return [
        LineView(
            line=line,
            window=usage[line.id][0],
            usage=usage[line.id][1],
            work=tuple(
                LinkedWork(
                    use_id=u.id,
                    work_item_id=u.work_item_id,
                    linked_at=u.created_at,
                    display_id=named[u.work_item_id][0] if u.work_item_id in named else None,
                    subject=named[u.work_item_id][1] if u.work_item_id in named else None,
                )
                for u in uses[line.id]
            ),
        )
        for line in lines
    ]


def lines_total(lines: Sequence[ContractLine]) -> Decimal:
    """What the contract's lines cost together (shown only with view_costs)."""
    return sum(
        (t for line in lines if (t := rules.line_total(line.quantity, line.unit_cost)) is not None),
        Decimal(0),
    )


async def _contract_for_change(
    session: AsyncSession, subject: Subject, contract_id: uuid.UUID, expected_version: int
) -> Contract:
    _require(subject, EDIT)
    row = await contracts_service._locked(session, contract_id)  # noqa: SLF001 - this module's own helper
    await contracts_service._fresh(session, row, expected_version)  # noqa: SLF001 - this module's own helper
    if row.status in _CLOSED:
        raise Conflict(code="contract_closed", params={"status": row.status})
    return row


def _checked(subject: Subject, sent: LineInput) -> LineInput:
    if sent.cost_sent:
        _require(subject, VIEW_COSTS)  # D-164: refused, never dropped
    found = rules.problems(
        description=sent.description,
        quantity=sent.quantity,
        unit_cost=sent.unit_cost,
        unit=sent.unit,
        entitled=sent.entitlement,
        alert_percent=sent.alert_percent,
    )
    if found:
        raise ValidationFailed(errors=[_error(f, c, **p) for f, c, p in found])
    return LineInput(
        description=" ".join(sent.description.split()),
        quantity=sent.quantity,
        unit_cost=None if sent.unit_cost is None else sent.unit_cost.quantize(CENT),
        period=sent.period,
        unit=sent.unit,
        entitlement=sent.entitlement,
        alert_percent=sent.alert_percent,
        cost_sent=sent.cost_sent,
    )


async def _done(
    session: AsyncSession,
    subject: Subject,
    row: Contract,
    changes: list[Change],
    *,
    source: Source,
) -> None:
    await contracts_service._saved(  # noqa: SLF001 - this module's own helper
        session, subject, row, changes, action="items_changed", source=source
    )


async def add_line(  # noqa: PLR0913 - the contract, the line, the If-Match and the source
    session: AsyncSession,
    subject: Subject,
    contract_id: uuid.UUID,
    sent: LineInput,
    *,
    expected_version: int,
    source: Source,
) -> Contract:
    """A new line at the end (contracts.edit; a unit cost needs view_costs)."""
    row = await _contract_for_change(session, subject, contract_id, expected_version)
    clean = _checked(subject, sent)
    count = int(
        await session.scalar(
            select(func.count()).where(
                ContractLine.contract_id == row.id, ContractLine.deleted_at.is_(None)
            )
        )
        or 0
    )
    if count >= rules.LINES_MAX:
        raise ValidationFailed(errors=[_error("lines", "too_many", max=rules.LINES_MAX)])
    last = await session.scalar(
        select(func.max(ContractLine.position)).where(ContractLine.contract_id == row.id)
    )
    session.add(
        ContractLine(
            id=new_id(),
            tenant_id=row.tenant_id,
            contract_id=row.id,
            position=0 if last is None else last + 1,
            description=clean.description,
            quantity=clean.quantity,
            unit_cost=clean.unit_cost,
            period=clean.period.value,
            entitlement_unit=clean.unit.value,
            entitlement=clean.entitlement,
            alert_percent=clean.alert_percent,
            created_by=subject.user_id,
            updated_by=subject.user_id,
        )
    )
    await session.flush()
    changes = [Change("lines", count, count + 1), Change("line_added", None, clean.description)]
    await _done(session, subject, row, changes, source=source)
    return row


async def _line_locked(session: AsyncSession, row: Contract, line_id: uuid.UUID) -> ContractLine:
    line = await session.scalar(
        select(ContractLine)
        .where(
            ContractLine.id == line_id,
            ContractLine.contract_id == row.id,
            ContractLine.deleted_at.is_(None),
        )
        .with_for_update()
    )
    if line is None:
        raise NotFound(code="contract_line_not_found")
    return line


async def update_line(  # noqa: PLR0913 - the contract, the line, the If-Match and the source
    session: AsyncSession,
    subject: Subject,
    contract_id: uuid.UUID,
    line_id: uuid.UUID,
    sent: LineInput,
    *,
    expected_version: int,
    source: Source,
) -> Contract:
    """Change a line (all of it is sent; a unit cost needs view_costs, else the old one stays)."""
    row = await _contract_for_change(session, subject, contract_id, expected_version)
    line = await _line_locked(session, row, line_id)
    clean = _checked(subject, sent)
    wanted: dict[str, Any] = {
        "description": clean.description,
        "quantity": clean.quantity,
        "period": clean.period.value,
        "entitlement_unit": clean.unit.value,
        "entitlement": clean.entitlement,
        "alert_percent": clean.alert_percent,
    }
    if clean.cost_sent:  # without the right a cost is never sent (refused above), so kept
        wanted["unit_cost"] = clean.unit_cost
    changes: list[Change] = []
    for name, value in wanted.items():
        before = getattr(line, name)
        if before == value:
            continue
        if name == "unit_cost":  # D-164: that it changed, never what it was or is
            changes.append(Change("line.unit_cost", line.description, line.description))
        else:
            changes.append(Change(f"line.{name}", _history(before), _history(value)))
        setattr(line, name, value)
    rearm = changes_entitlement(changes)
    if rearm:
        line.alerted_period_start = None  # a new entitlement starts its alert afresh
    if changes:
        line.updated_by = subject.user_id
        await _done(session, subject, row, changes, source=source)
    if rearm:  # a lowered entitlement can already be past its alert line (lane A's review)
        await check_alerts(session, [line.id])
    return row


def changes_entitlement(changes: Sequence[Change]) -> bool:
    """Whether a change touches what the alert is measured against."""
    watched = {"line.entitlement", "line.entitlement_unit", "line.period", "line.alert_percent"}
    return any(c.field in watched for c in changes)


async def remove_line(  # noqa: PLR0913 - the contract, the line, the If-Match and the source
    session: AsyncSession,
    subject: Subject,
    contract_id: uuid.UUID,
    line_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
) -> Contract:
    """Remove a line (soft delete; its linked work stays recorded with it)."""
    row = await _contract_for_change(session, subject, contract_id, expected_version)
    line = await _line_locked(session, row, line_id)
    line.deleted_at = datetime.now(UTC)
    line.updated_by = subject.user_id
    await _done(
        session, subject, row, [Change("line_removed", line.description, None)], source=source
    )
    return row


async def link_work(  # noqa: PLR0913 - the contract, the line, the work item, If-Match, source
    session: AsyncSession,
    subject: Subject,
    contract_id: uuid.UUID,
    line_id: uuid.UUID,
    work_item_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
) -> Contract:
    """Record that an incident was handled under the line (one call-out; its worklogs count)."""
    row = await _contract_for_change(session, subject, contract_id, expected_version)
    line = await _line_locked(session, row, line_id)
    # Re-checked at write time (lane C, rule 8): never an ID the browser held, on trust.
    named = await work_port.visible_incidents()(session, subject, [work_item_id])
    if work_item_id not in named:  # unknown, gone, or not one this person may see: alike
        raise ValidationFailed(errors=[_error("work_item_id", "contract_line_work_not_found")])
    already = await session.scalar(
        select(ContractLineUse.id).where(
            ContractLineUse.line_id == line.id,
            ContractLineUse.work_item_id == work_item_id,
            ContractLineUse.deleted_at.is_(None),
        )
    )
    if already is not None:
        raise ValidationFailed(errors=[_error("work_item_id", "contract_line_work_linked")])
    # Usage reads at most USES_PER_LINE links (a bounded read), so one more would go uncounted
    # and could hide the 80 % notice: refused instead (lane A's #1073 review).
    linked = await session.scalar(
        select(func.count())
        .select_from(ContractLineUse)
        .where(ContractLineUse.line_id == line.id, ContractLineUse.deleted_at.is_(None))
    )
    if (linked or 0) >= USES_PER_LINE:
        raise ValidationFailed(
            errors=[_error("work_item_id", "contract_line_work_full", max=USES_PER_LINE)]
        )
    session.add(
        ContractLineUse(
            id=new_id(),
            tenant_id=row.tenant_id,
            line_id=line.id,
            work_item_id=work_item_id,
            created_by=subject.user_id,
            updated_by=subject.user_id,
        )
    )
    await session.flush()
    change = Change("line_work_linked", line.description, named[work_item_id][0])
    await _done(session, subject, row, [change], source=source)
    await check_alerts(session, [line.id])
    return row


async def unlink_work(  # noqa: PLR0913 - the contract, the line, the use, If-Match, source
    session: AsyncSession,
    subject: Subject,
    contract_id: uuid.UUID,
    line_id: uuid.UUID,
    use_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
) -> Contract:
    """Take a work item off the line (linked by mistake)."""
    row = await _contract_for_change(session, subject, contract_id, expected_version)
    line = await _line_locked(session, row, line_id)
    use = await session.scalar(
        select(ContractLineUse).where(
            ContractLineUse.id == use_id,
            ContractLineUse.line_id == line.id,
            ContractLineUse.deleted_at.is_(None),
        )
    )
    if use is None:
        raise NotFound(code="contract_line_work_not_found")
    use.deleted_at = datetime.now(UTC)
    use.updated_by = subject.user_id
    change = Change("line_work_unlinked", line.description, None)
    await _done(session, subject, row, [change], source=source)
    return row


# --- the alert (REQ-CON-009 AC2) ----------------------------------------------------------------


async def lines_using(session: AsyncSession, work_item_ids: Sequence[uuid.UUID]) -> list[uuid.UUID]:
    """The live lines these work items are linked to (for a worklog change)."""
    if not work_item_ids:
        return []
    return list(
        await session.scalars(
            select(ContractLineUse.line_id)
            .where(
                ContractLineUse.work_item_id.in_(list(work_item_ids)),
                ContractLineUse.deleted_at.is_(None),
            )
            .distinct()
        )
    )


async def check_alerts(session: AsyncSession, line_ids: Sequence[uuid.UUID]) -> int:
    """Tell the owner of each line whose use reached its alert percent this period; how many.

    Once per line and period: `alerted_period_start` is set by a conditional UPDATE (only while
    it is not this period's start), and only the caller whose UPDATE took the row sends.
    """
    if not line_ids:
        return 0
    zone = await contracts_service.tenant_zone(session)
    today = await contracts_service.tenant_today(session)
    sent = 0
    lines = list(
        await session.scalars(
            select(ContractLine).where(
                ContractLine.id.in_(list(line_ids)),
                ContractLine.deleted_at.is_(None),
                ContractLine.entitlement_unit != EntitlementUnit.NONE.value,
            )
        )
    )
    for line in lines:
        contract = await session.get(Contract, line.contract_id)
        if contract is None or contract.deleted_at is not None or contract.status in _CLOSED:
            continue
        rows, uses = await _rows(session, contract.id)
        own = [r for r in rows if r.id == line.id]
        found = (await _usage(session, own, uses, contract, today=today, zone=zone)).get(line.id)
        if found is None:
            continue
        window, usage = found
        if window is None or usage is None or not rules.crossed(line.alert_percent, usage):
            continue
        taken = await session.scalar(
            update(ContractLine)
            .where(
                ContractLine.id == line.id,
                (ContractLine.alerted_period_start.is_(None))
                | (ContractLine.alerted_period_start != window.start),
            )
            .values(alerted_period_start=window.start)
            .returning(ContractLine.id)
        )
        if taken is None:  # another runner, or this period's notice already went
            continue
        await record_event(
            session,
            ContractEntitlementLow(contract_id=contract.id, line_id=line.id, percent=usage.percent),
            aggregate_id=contract.id,
        )
        sent += 1
    return sent


PART_CHANGED = "work_items.part.changed"  # work_items' event, by its type string (rule e)


async def on_part_changed(envelope: EventEnvelope, session: AsyncSession | None) -> None:
    """A worklog changed on a work item: re-check the alerts of the lines it is linked to.

    Idempotent: a line's notice goes once per period whatever runs again (check_alerts).
    """
    assert session is not None  # noqa: S101 - transactional consumer
    if envelope.payload.get("part") != "worklog":
        return
    item = uuid.UUID(str(envelope.payload["work_item_id"]))
    await check_alerts(session, await lines_using(session, [item]))


__all__ = [
    "LineInput",
    "LineView",
    "LinkedWork",
    "add_line",
    "check_alerts",
    "lines_of",
    "lines_total",
    "lines_using",
    "link_work",
    "remove_line",
    "unlink_work",
    "update_line",
]
