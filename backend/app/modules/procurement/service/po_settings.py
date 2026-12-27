"""Purchase order numbers, the tenant's setting (D-234; the rules in domain/po_numbers.py).

- `number_format(session)`: the saved format, or the defaults (`PO-142`) when none is saved.
- `next_po_number(session)`: the next order's number, drawn in the caller's transaction from
  the counter the format names (the continuous `PO` one, or this year's when restarting), the
  year being the tenant's today.
- `save(session, subject, values, expected_version)`: `purchase_orders.configure` (admins),
  If-Match, field history, outbox. Switching "restart each year" mid-year moves a counter in
  the same transaction, under its lock and never backwards, so no number is ever given twice:
  - on: this year's counter starts after the continuous one (PO-2026-0143, never a second 0001);
  - off: the continuous counter goes past this year's last number.
- Existing numbers are never changed: the format is applied when an order is created.
- WP-065 B5: the invoice match tolerance (a percent and an amount, both 0 by default: any
  difference is flagged), saved the same way.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SESSION_TENANT_KEY
from app.core.errors import Conflict, FieldError, PermissionDenied, ValidationFailed
from app.modules.identity_access import Subject
from app.modules.procurement.domain import po_numbers as rules
from app.modules.procurement.domain.invoices import TOLERANCE_PERCENT_MAX, Tolerance
from app.modules.procurement.domain.po_numbers import NumberFormat
from app.modules.procurement.domain.purchase_orders import COST_MAX
from app.modules.procurement.events import ProcurementSettingsChanged
from app.modules.procurement.infra.models import ProcurementSettings
from app.modules.procurement.service.contracts import tenant_today
from app.shared.db.display_ids import (
    DisplayIdSequence,
    last_number,
    next_display_number,
    set_next_number,
)
from app.shared.events import record_event
from app.shared.history import Change, Source, record_changes
from app.shared.history.conflicts import stale_version

CONFIGURE = "purchase_orders.configure"
RECORD_TYPE = "procurement_settings"
FIELDS = {  # API name (= NumberFormat attribute) → column
    "prefix": "po_prefix",
    "with_year": "po_with_year",
    "padding": "po_padding",
    "restart_yearly": "po_restart_yearly",
}
TOLERANCE_FIELDS = {  # API name → column (B5)
    "invoice_tolerance_percent": "invoice_tolerance_percent",
    "invoice_tolerance_amount": "invoice_tolerance_amount",
}


@dataclass(frozen=True, slots=True)
class Saved:
    """The settings as read: the format, its version, and the next number (never reserved)."""

    format: NumberFormat
    version: int
    next_number: str
    tolerance: Tolerance = field(default_factory=Tolerance)


def _format_of(row: ProcurementSettings | None) -> NumberFormat:
    if row is None:
        return NumberFormat()
    return NumberFormat(
        prefix=row.po_prefix,
        with_year=row.po_with_year,
        padding=row.po_padding,
        restart_yearly=row.po_restart_yearly,
    )


def _tolerance_of(row: ProcurementSettings | None) -> Tolerance:
    if row is None:
        return Tolerance()
    return Tolerance(percent=row.invoice_tolerance_percent, amount=row.invoice_tolerance_amount)


def _tolerance_problems(t: Tolerance) -> list[tuple[str, str]]:
    problems: list[tuple[str, str]] = []
    if not Decimal(0) <= t.percent <= TOLERANCE_PERCENT_MAX:
        problems.append(("invoice_tolerance_percent", "out_of_range"))
    if not Decimal(0) <= t.amount < COST_MAX:
        problems.append(("invoice_tolerance_amount", "out_of_range"))
    return problems


def _tenant(session: AsyncSession) -> uuid.UUID:
    context = session.info.get(SESSION_TENANT_KEY)
    if context is None:
        msg = "procurement settings need a tenant session"
        raise TypeError(msg)
    return uuid.UUID(str(context.tenant_id))


async def number_format(session: AsyncSession) -> NumberFormat:
    """The tenant's purchase order number format (the defaults when none is saved)."""
    return _format_of(await session.get(ProcurementSettings, _tenant(session)))


async def next_po_number(session: AsyncSession) -> str:
    """Reserve the next order's number in the caller's transaction (D-234).

    The settings row is read FOR SHARE: a save switching "restart each year" (FOR UPDATE) waits
    for this order, or this order waits for it, so the format read and the counter drawn always
    belong to the same side of the switch.
    """
    row = await session.scalar(
        select(ProcurementSettings)
        .where(ProcurementSettings.tenant_id == _tenant(session))
        .with_for_update(read=True)
    )
    fmt = _format_of(row)
    year = (await tenant_today(session)).year
    number = await next_display_number(session, rules.counter_key(fmt, year))
    return rules.format_number(fmt, year, number)


async def _preview(session: AsyncSession, fmt: NumberFormat) -> str:
    year = (await tenant_today(session)).year
    return rules.format_number(
        fmt, year, await last_number(session, rules.counter_key(fmt, year)) + 1
    )


async def read(session: AsyncSession, subject: Subject) -> Saved:
    """The settings and the next number they give (admins; nothing reserved)."""
    if not subject.holds(CONFIGURE):
        raise PermissionDenied(code="permission_denied")
    row = await session.get(ProcurementSettings, _tenant(session))
    fmt = _format_of(row)
    return Saved(
        fmt,
        row.version if row is not None else 0,
        await _preview(session, fmt),
        _tolerance_of(row),
    )


async def _counter_step(session: AsyncSession, before: NumberFormat, after: NumberFormat) -> None:
    """Move a counter so that a mid-year switch never gives a number twice (D-234)."""
    step = rules.switch(before, after)
    if not (step.start_year_from_continuous or step.raise_continuous_past_year):
        return
    year = (await tenant_today(session)).year
    yearly = rules.counter_key(NumberFormat(with_year=True, restart_yearly=True), year)
    if step.start_year_from_continuous:
        source, target = rules.CONTINUOUS_KEY, yearly
    else:
        source, target = yearly, rules.CONTINUOUS_KEY
    # Both counters locked (in key order), so no order draws from either while one is moved.
    for key in sorted({source, target}):
        await session.scalar(
            select(DisplayIdSequence.last_value)
            .where(DisplayIdSequence.prefix == key)
            .with_for_update()
        )
    wanted = await last_number(session, source) + 1
    if wanted > await last_number(session, target) + 1:  # never backwards (set_next_number)
        await set_next_number(session, target, wanted)


async def save(
    session: AsyncSession,
    subject: Subject,
    values: Mapping[str, Any],  # Any: the request's JSON
    *,
    expected_version: int,
    source: Source,
) -> Saved:
    """Change the fields sent (If-Match; version 0 while nothing is saved yet)."""
    if not subject.holds(CONFIGURE):
        raise PermissionDenied(code="permission_denied")
    tenant = _tenant(session)
    row = await session.scalar(
        select(ProcurementSettings).where(ProcurementSettings.tenant_id == tenant).with_for_update()
    )
    current = row.version if row is not None else 0
    if current != expected_version:
        if row is None:  # a version sent for settings nobody has saved yet
            raise Conflict(
                code="version_conflict",
                params={"expected_version": expected_version, "current_version": 0},
            )
        raise await stale_version(
            session, row, expected_version=expected_version, record_type=RECORD_TYPE,
            record_id=tenant,
        )  # fmt: skip
    before = _format_of(row)
    given = {k: values[k] for k in FIELDS if k in values}
    after = NumberFormat(
        prefix=str(given.get("prefix", before.prefix)),
        with_year=bool(given.get("with_year", before.with_year)),
        padding=int(given.get("padding", before.padding)),
        restart_yearly=bool(given.get("restart_yearly", before.restart_yearly)),
    )
    old_tolerance = _tolerance_of(row)
    new_tolerance = Tolerance(
        percent=Decimal(str(values.get("invoice_tolerance_percent", old_tolerance.percent))),
        amount=Decimal(str(values.get("invoice_tolerance_amount", old_tolerance.amount))),
    )
    problems = rules.problems(after, before=before) + _tolerance_problems(new_tolerance)
    if problems:
        raise ValidationFailed(
            errors=[
                FieldError(field=f"body.{f}", code=c, message_key=f"errors.field.{c}")
                for f, c in problems
            ]
        )
    changes = [
        Change(name, getattr(before, name), getattr(after, name))
        for name in FIELDS
        if getattr(before, name) != getattr(after, name)
    ]
    if old_tolerance.percent != new_tolerance.percent:
        changes.append(
            Change(
                "invoice_tolerance_percent", str(old_tolerance.percent), str(new_tolerance.percent)
            )
        )
    if old_tolerance.amount != new_tolerance.amount:
        changes.append(
            Change("invoice_tolerance_amount", str(old_tolerance.amount), str(new_tolerance.amount))
        )
    if not changes:
        return Saved(before, current, await _preview(session, before), old_tolerance)
    await _counter_step(session, before, after)
    if row is None:
        row = ProcurementSettings(tenant_id=tenant, version=0)
        session.add(row)
    for name, column in FIELDS.items():
        setattr(row, column, getattr(after, name))
    row.invoice_tolerance_percent = new_tolerance.percent
    row.invoice_tolerance_amount = new_tolerance.amount
    row.version = current + 1
    row.updated_by = subject.user_id
    await session.flush()
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=tenant,
        version=row.version,
        kind="updated",
        changes=changes,
        source=source,
    )
    await record_event(
        session,
        ProcurementSettingsChanged(changed_fields=sorted(c.field for c in changes)),
        aggregate_id=tenant,
        aggregate_version=row.version,
    )
    return Saved(after, row.version, await _preview(session, after), new_tolerance)
