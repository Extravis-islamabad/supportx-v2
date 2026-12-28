"""A purchase order's invoices and the three-way match (WP-065 B5; PUR-011, PUR-012).

Rights (the coordinator 12-23, interim until Haider's 24 Dec answer): an invoice is money, so
reading the order's invoices needs `purchase_orders.view_costs` (D-164; without it they don't
exist: 404); adding, changing and removing one needs `purchase_orders.edit` as well; accepting
or disputing a flagged one needs `purchase_orders.match_invoices`. Neither the person who
entered an invoice nor the one who last changed it accepts it (no self-approval on money,
Haider 12-15); either may dispute it.

An invoice is a child of its order, as the lines are: each change is made under the ORDER's
version (If-Match), bumps it, goes in its history (never an amount: that it changed, not what
it was) and sends `purchase_order.changed` (so every screen on the order follows live) plus
`purchase_order.invoice_changed` (IDs and the match state only, condition 4).

Matching runs on the invoice being saved, against the order's other live invoices
(domain/invoices.py): the one that tips a line over what was received is flagged, not those
already there. A change to a decided invoice's lines or amount undoes the decision.
The first live invoice on a received order moves it to invoice received; removing the last one
moves it back (PUR-011 AC1).
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Literal

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import Database
from app.core.errors import Conflict, NotFound, PermissionDenied, ValidationFailed
from app.core.logging import get_logger
from app.core.tenancy import TenantContext
from app.modules.identity_access import Subject, user_names
from app.modules.procurement.domain import invoices as rules
from app.modules.procurement.domain.invoices import Billed, MatchReason, MatchState, Tolerance
from app.modules.procurement.domain.purchase_orders import CENT, PoStatus
from app.modules.procurement.events import InvoiceChange, PoInvoiceChanged, PoInvoicePaymentDue
from app.modules.procurement.infra.models import (
    PoInvoice,
    PoInvoiceLine,
    ProcurementSettings,
    PurchaseOrder,
    PurchaseOrderLine,
)
from app.modules.procurement.service import purchase_orders as orders
from app.modules.procurement.service.contracts import tenant_today
from app.shared.events import record_event
from app.shared.history import Change, Source
from app.shared.ids import new_id
from app.shared.tenants import PausedCategory, Skip, each_tenant

VIEW_COSTS = orders.VIEW_COSTS
EDIT = orders.EDIT
MATCH = "purchase_orders.match_invoices"
READ: tuple[str, ...] = (orders.VIEW, VIEW_COSTS)  # every right needed to see invoices
WRITE: tuple[str, ...] = (orders.VIEW, EDIT, VIEW_COSTS)  # ... to add, change or remove one
DECIDE: tuple[str, ...] = (orders.VIEW, MATCH, VIEW_COSTS)  # ... to accept or dispute one
REMIND_DAYS = 3  # PUR-011 AC2: told 3 days before the due date
SWEEP_BATCH = 500
log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class InvoiceInput:
    """An invoice as sent: the header and its lines."""

    number: str
    received_on: date
    due_on: date | None
    amount: Decimal
    comments: str | None
    remind: bool
    lines: tuple[Billed, ...]


@dataclass(frozen=True, slots=True)
class OrderInvoices:
    """An order's live invoices with their lines, and what they bill together."""

    invoices: list[PoInvoice]
    lines: dict[uuid.UUID, list[PoInvoiceLine]]
    invoiced_total: Decimal
    outstanding: Decimal


def _holds(subject: Subject, rights: tuple[str, ...]) -> bool:
    return all(subject.holds(r) for r in rights)


def may_read(subject: Subject) -> bool:
    """Whether the reader sees an order's invoices at all."""
    return _holds(subject, READ)


def _require_read(subject: Subject) -> None:
    # Without the cost right an order has no invoices to this reader (never "you may not").
    if not may_read(subject):
        raise NotFound(code="purchase_order_invoice_not_found")


def _require(subject: Subject, rights: tuple[str, ...]) -> None:
    _require_read(subject)
    for right in rights:
        if not subject.holds(right):
            raise PermissionDenied(params={"permission": right})


async def tolerance(session: AsyncSession) -> Tolerance:
    """The tenant's match tolerance; 0 and 0 until an admin sets it."""
    row = await session.scalar(
        select(ProcurementSettings).where(
            ProcurementSettings.tenant_id == orders._tenant(session)  # noqa: SLF001 - this module's own helper
        )
    )
    if row is None:
        return Tolerance()
    return Tolerance(percent=row.invoice_tolerance_percent, amount=row.invoice_tolerance_amount)


async def _live(session: AsyncSession, order_id: uuid.UUID) -> list[PoInvoice]:
    return list(
        await session.scalars(
            select(PoInvoice)
            .where(PoInvoice.purchase_order_id == order_id, PoInvoice.deleted_at.is_(None))
            .order_by(PoInvoice.received_on, PoInvoice.created_at, PoInvoice.id)
        )
    )


async def live_invoice_count(session: AsyncSession, order_id: uuid.UUID) -> int:
    """How many live invoices the order has (receiving asks, PUR-011 AC1)."""
    return len(await _live(session, order_id))


async def _lines_of(
    session: AsyncSession, invoice_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, list[PoInvoiceLine]]:
    found: dict[uuid.UUID, list[PoInvoiceLine]] = {i: [] for i in invoice_ids}
    if invoice_ids:
        for line in await session.scalars(
            select(PoInvoiceLine).where(PoInvoiceLine.invoice_id.in_(list(invoice_ids)))
        ):
            found[line.invoice_id].append(line)
    return found


def _domain(invoice: PoInvoice, lines: Sequence[PoInvoiceLine]) -> rules.Invoice:
    return rules.Invoice(
        invoice.id,
        invoice.amount,
        tuple(Billed(ln.purchase_order_line_id, ln.quantity, ln.unit_cost) for ln in lines),
    )


async def invoices_of(
    session: AsyncSession, subject: Subject, order_id: uuid.UUID
) -> OrderInvoices:
    """The order's live invoices, oldest first, with the invoiced and outstanding amounts."""
    _require_read(subject)
    order = await orders.get_order(session, subject, order_id)
    found = await _live(session, order.id)
    lines = await _lines_of(session, [i.id for i in found])
    invoiced = rules.invoiced_total(_domain(i, lines[i.id]) for i in found)
    return OrderInvoices(
        found, lines, invoiced.quantize(CENT), (order.total - invoiced).quantize(CENT)
    )


async def people_names(session: AsyncSession, invoices: Sequence[PoInvoice]) -> dict[str, str]:
    """{user id: display name} of who entered and who decided each invoice (names only)."""
    ids = {str(i.created_by) for i in invoices if i.created_by is not None}
    ids |= {str(i.decided_by) for i in invoices if i.decided_by is not None}
    return await user_names(session, sorted(ids))


def _order_lines(rows: Sequence[PurchaseOrderLine]) -> dict[uuid.UUID, rules.OrderLine]:
    return {r.id: rules.OrderLine(r.id, r.quantity, r.received_quantity, r.unit_cost) for r in rows}


def _refuse(found: list[rules.Problem]) -> None:
    if found:
        raise ValidationFailed(
            errors=[orders._error(where, code, **params) for where, code, params in found]  # noqa: SLF001 - this module's own helper
        )


async def _number_taken(
    session: AsyncSession, order_id: uuid.UUID, number: str, but: uuid.UUID | None
) -> bool:
    statement = select(func.count()).where(
        PoInvoice.purchase_order_id == order_id,
        PoInvoice.deleted_at.is_(None),
        func.lower(func.btrim(PoInvoice.number)) == number.strip().lower(),
    )
    if but is not None:
        statement = statement.where(PoInvoice.id != but)
    return bool(await session.scalar(statement))


async def _order_for_change(
    session: AsyncSession, order_id: uuid.UUID, expected_version: int
) -> tuple[PurchaseOrder, list[PurchaseOrderLine]]:
    order = await orders._locked(session, order_id)  # noqa: SLF001 - this module's own helper
    await orders._fresh(session, order, expected_version)  # noqa: SLF001 - this module's own helper
    if PoStatus(order.status) not in rules.INVOICEABLE:
        raise Conflict(code="purchase_order_not_invoiceable", params={"status": order.status})
    return order, await orders.lines_of(session, order.id)


async def _invoice_locked(
    session: AsyncSession, order: PurchaseOrder, invoice_id: uuid.UUID
) -> PoInvoice:
    row = await session.scalar(
        select(PoInvoice)
        .where(
            PoInvoice.id == invoice_id,
            PoInvoice.purchase_order_id == order.id,
            PoInvoice.deleted_at.is_(None),
        )
        .with_for_update()
    )
    if row is None:
        raise NotFound(code="purchase_order_invoice_not_found")
    return row


async def _checked(
    session: AsyncSession,
    order: PurchaseOrder,
    lines: Sequence[PurchaseOrderLine],
    sent: InvoiceInput,
    *,
    but: uuid.UUID | None,
) -> InvoiceInput:
    """The input cleaned and checked (422s), the number free on this order."""
    comments = (sent.comments or "").strip() or None
    cleaned = InvoiceInput(
        number=" ".join(sent.number.split()),
        received_on=sent.received_on,
        due_on=sent.due_on,
        amount=sent.amount.quantize(CENT),  # as stored (numeric(16, 2)), so sums read as cents
        comments=comments,
        remind=sent.remind,
        lines=tuple(Billed(b.line_id, b.quantity, b.unit_cost.quantize(CENT)) for b in sent.lines),
    )
    problems = rules.input_problems(
        number=cleaned.number,
        received_on=cleaned.received_on,
        due_on=cleaned.due_on,
        amount=cleaned.amount,
        lines=cleaned.lines,
        order_lines=_order_lines(lines),
    )
    if comments is not None and len(comments) > rules.COMMENTS_MAX:
        problems.append(("comments", "value_too_long", {"max": rules.COMMENTS_MAX}))
    if cleaned.remind and cleaned.due_on is None:
        problems.append(("remind", "invoice_reminder_needs_due_date", {}))
    _refuse(problems)
    if await _number_taken(session, order.id, cleaned.number, but):
        _refuse([("number", "invoice_number_taken", {})])
    return cleaned


async def _matched(
    session: AsyncSession,
    order: PurchaseOrder,
    lines: Sequence[PurchaseOrderLine],
    invoice: PoInvoice,
    billed: Sequence[Billed],
) -> list[MatchReason]:
    others = [i for i in await _live(session, order.id) if i.id != invoice.id]
    other_lines = await _lines_of(session, [i.id for i in others])
    return rules.match(
        rules.Invoice(invoice.id, invoice.amount, tuple(billed)),
        others=[_domain(i, other_lines[i.id]) for i in others],
        order_lines=_order_lines(lines),
        tax_rate=order.tax_rate,
        tolerance=await tolerance(session),
    )


def _set_match(invoice: PoInvoice, reasons: Sequence[MatchReason]) -> None:
    invoice.match_state = rules.state_after_save(reasons).value
    invoice.match_reasons = [r.value for r in reasons]
    invoice.decided_by = None
    invoice.decided_at = None
    invoice.decision_reason = None


async def _write_lines(session: AsyncSession, invoice: PoInvoice, billed: Sequence[Billed]) -> None:
    await session.execute(delete(PoInvoiceLine).where(PoInvoiceLine.invoice_id == invoice.id))
    for b in billed:
        session.add(
            PoInvoiceLine(
                id=new_id(),
                tenant_id=invoice.tenant_id,
                invoice_id=invoice.id,
                purchase_order_line_id=b.line_id,
                quantity=b.quantity,
                unit_cost=b.unit_cost,
            )
        )


async def _done(  # noqa: PLR0913 - the order, the invoice, what happened, who, how, why
    session: AsyncSession,
    subject: Subject,
    order: PurchaseOrder,
    invoice: PoInvoice,
    *,
    action: InvoiceChange,
    changes: list[Change],
    source: Source,
    reason: str | None = None,
) -> None:
    """The order's status, version, history and events after an invoice change."""
    await session.flush()
    live = len(await _live(session, order.id))
    status = rules.status_after(PoStatus(order.status), live_invoices=live)
    if status.value != order.status:
        changes.append(Change("status", order.status, status.value))
        order.status = status.value
        order.status_changed_at = datetime.now(UTC)
    kind: Literal["status_changed", "updated"] = (
        "status_changed" if any(c.field == "status" for c in changes) else "updated"
    )
    await orders._saved(  # noqa: SLF001 - this module's own helper
        session, subject, order, changes, action=kind, source=source, reason=reason
    )
    await record_event(
        session,
        PoInvoiceChanged(
            invoice_id=invoice.id,
            purchase_order_id=order.id,
            action=action,
            match_state=invoice.match_state,
            match_reasons=list(invoice.match_reasons),
        ),
        aggregate_id=invoice.id,
    )


async def add_invoice(  # noqa: PLR0913 - the order, the invoice, the If-Match and the source
    session: AsyncSession,
    subject: Subject,
    order_id: uuid.UUID,
    sent: InvoiceInput,
    *,
    expected_version: int,
    source: Source,
) -> tuple[PurchaseOrder, PoInvoice]:
    """Enter a vendor's invoice against the order, matched at once."""
    _require(subject, WRITE)
    order, lines = await _order_for_change(session, order_id, expected_version)
    cleaned = await _checked(session, order, lines, sent, but=None)
    invoice = PoInvoice(
        id=new_id(),
        tenant_id=order.tenant_id,
        purchase_order_id=order.id,
        number=cleaned.number,
        received_on=cleaned.received_on,
        due_on=cleaned.due_on,
        amount=cleaned.amount,
        comments=cleaned.comments,
        remind=cleaned.remind,
        match_state=MatchState.MATCHED.value,
        match_reasons=[],
        created_by=subject.user_id,
        updated_by=subject.user_id,
    )
    _set_match(invoice, await _matched(session, order, lines, invoice, cleaned.lines))
    session.add(invoice)
    await session.flush()
    await _write_lines(session, invoice, cleaned.lines)
    changes = [
        Change("invoice_added", None, cleaned.number),
        Change("invoice.match_state", None, invoice.match_state),
    ]
    await _done(session, subject, order, invoice, action="added", changes=changes, source=source)
    return order, invoice


async def update_invoice(  # noqa: PLR0913 - the order, the invoice, the If-Match and the source
    session: AsyncSession,
    subject: Subject,
    order_id: uuid.UUID,
    invoice_id: uuid.UUID,
    sent: InvoiceInput,
    *,
    expected_version: int,
    source: Source,
) -> tuple[PurchaseOrder, PoInvoice]:
    """Change an invoice (all of it is sent); matched again, a decision undone by a change."""
    _require(subject, WRITE)
    order, lines = await _order_for_change(session, order_id, expected_version)
    invoice = await _invoice_locked(session, order, invoice_id)
    cleaned = await _checked(session, order, lines, sent, but=invoice.id)
    before_lines = sorted(
        (ln.purchase_order_line_id, ln.quantity, ln.unit_cost)
        for ln in (await _lines_of(session, [invoice.id]))[invoice.id]
    )
    after_lines = sorted((b.line_id, b.quantity, b.unit_cost) for b in cleaned.lines)
    billing_changed = invoice.amount != cleaned.amount or before_lines != after_lines
    changes: list[Change] = []
    for name in ("number", "received_on", "due_on", "comments", "remind"):
        old, new = getattr(invoice, name), getattr(cleaned, name)
        if old != new:
            changes.append(Change(f"invoice.{name}", orders._history(old), orders._history(new)))  # noqa: SLF001 - this module's own helper
            setattr(invoice, name, new)
    if invoice.due_on != cleaned.due_on or not cleaned.remind:
        invoice.reminded_on = None  # a new due date (or the reminder off) starts afresh
    if billing_changed:
        # D-164 for history too: that the billing changed, never the amounts.
        changes.append(Change("invoice.billing", invoice.number, invoice.number))
        invoice.amount = cleaned.amount
        await _write_lines(session, invoice, cleaned.lines)
        state = invoice.match_state
        _set_match(invoice, await _matched(session, order, lines, invoice, cleaned.lines))
        if invoice.match_state != state:
            changes.append(Change("invoice.match_state", state, invoice.match_state))
    if not changes:
        return order, invoice
    invoice.updated_by = subject.user_id
    await _done(session, subject, order, invoice, action="updated", changes=changes, source=source)
    return order, invoice


async def remove_invoice(  # noqa: PLR0913 - the order, the invoice, the If-Match and the source
    session: AsyncSession,
    subject: Subject,
    order_id: uuid.UUID,
    invoice_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
) -> PurchaseOrder:
    """Remove an invoice entered by mistake (soft delete; its lines stay with it)."""
    _require(subject, WRITE)
    order, _ = await _order_for_change(session, order_id, expected_version)
    invoice = await _invoice_locked(session, order, invoice_id)
    invoice.deleted_at = datetime.now(UTC)
    invoice.updated_by = subject.user_id
    changes = [Change("invoice_removed", invoice.number, None)]
    await _done(session, subject, order, invoice, action="removed", changes=changes, source=source)
    return order


async def decide(  # noqa: PLR0913 - the order, the invoice, the decision, the If-Match, the source
    session: AsyncSession,
    subject: Subject,
    order_id: uuid.UUID,
    invoice_id: uuid.UUID,
    *,
    accept: bool,
    reason: str,
    expected_version: int,
    source: Source,
) -> tuple[PurchaseOrder, PoInvoice]:
    """Accept or dispute a flagged invoice, with a reason: who, when and why are kept (AC2)."""
    _require(subject, DECIDE)
    text = " ".join(reason.split())
    if not text:
        _refuse([("reason", "required", {})])
    if len(text) > rules.REASON_MAX:
        _refuse([("reason", "value_too_long", {"max": rules.REASON_MAX})])
    order, _ = await _order_for_change(session, order_id, expected_version)
    invoice = await _invoice_locked(session, order, invoice_id)
    refused = rules.decide_problems(
        MatchState(invoice.match_state),
        accept=accept,
        entered_by=invoice.created_by,
        changed_by=invoice.updated_by,
        actor=subject.user_id,
    )
    if "invoice_self_accept" in refused:
        raise PermissionDenied(code="invoice_self_accept")
    if refused:
        raise Conflict(code=refused[0], params={"state": invoice.match_state})
    before = invoice.match_state
    invoice.match_state = (MatchState.ACCEPTED if accept else MatchState.DISPUTED).value
    invoice.decided_by = subject.user_id
    invoice.decided_at = datetime.now(UTC)
    invoice.decision_reason = text
    invoice.updated_by = subject.user_id
    changes = [Change("invoice.match_state", before, invoice.match_state)]
    action: InvoiceChange = "accepted" if accept else "disputed"
    await _done(
        session, subject, order, invoice, action=action, changes=changes, source=source, reason=text
    )
    return order, invoice


# --- the payment reminder (PUR-011 AC2) --------------------------------------------------------


async def remind_payments_due(session: AsyncSession, today: date) -> int:
    """Tell the requester of each invoice due within 3 days whose reminder is on; how many.

    Each is sent ONCE: `reminded_on` is set by a conditional UPDATE (only while still unset), and
    only the runner whose UPDATE took the row sends the event, so two runners, or a rerun the
    same day, never send it twice. A new due date, or the reminder switched off and on, starts
    afresh (update_invoice). An invoice already past due when the reminder was switched on is
    told at the next run, once.
    """
    sent = 0
    after: uuid.UUID | None = None
    while True:
        statement = (
            select(PoInvoice.id)
            .where(
                PoInvoice.deleted_at.is_(None),
                PoInvoice.remind,
                PoInvoice.reminded_on.is_(None),
                PoInvoice.due_on <= today + timedelta(days=REMIND_DAYS),
            )
            .order_by(PoInvoice.id)
            .limit(SWEEP_BATCH)
        )
        if after is not None:
            statement = statement.where(PoInvoice.id > after)
        batch = list(await session.scalars(statement))
        if not batch:
            return sent
        after = batch[-1]
        taken = await session.execute(
            update(PoInvoice)
            .where(PoInvoice.id.in_(batch), PoInvoice.reminded_on.is_(None))
            .values(reminded_on=today)
            .returning(PoInvoice.id, PoInvoice.purchase_order_id, PoInvoice.due_on)
        )
        for invoice_id, order_id, due_on in taken.all():
            if due_on is None:  # the WHERE needs a due date; kept for the type checker
                continue
            await record_event(
                session,
                PoInvoicePaymentDue(
                    invoice_id=invoice_id,
                    purchase_order_id=order_id,
                    days=max((due_on - today).days, 0),
                ),
                aggregate_id=invoice_id,
            )
            sent += 1


# Paused for a read-only tenant (D-212: no writes); the next writable run catches up.
WHEN_READ_ONLY = Skip(PausedCategory.AUTOMATIONS)


async def reminder_sweep(database: Database, settings: Settings) -> None:
    """Hourly, in every tenant (RLS set): the tenant's today, in its own time zone."""
    del settings
    async for tenant in each_tenant(
        database, purpose="procurement__invoice_reminders", when_read_only=WHEN_READ_ONLY
    ):
        async with database.tenant_session(TenantContext(tenant)) as session:
            sent = await remind_payments_due(session, await tenant_today(session))
        if sent:
            log.info("invoice_reminders_sent", tenant_id=str(tenant), sent=sent)
