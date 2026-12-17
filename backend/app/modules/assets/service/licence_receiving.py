"""Licences received from a purchase order line (WP-065 L3; REQ-SAM-010 AC3).

Procurement's receiving (lane B's B3) calls `receive_licences` in-process, inside its own
receive transaction, for each software line it receives: the receipt rows and these licences
commit or roll back together, and each licence's event goes out through the same outbox.

Procurement passes everything a licence needs (the order, the line, the vendor, the received
quantity, the unit cost and its currency, and later the cost centre), so assets never reads
procurement's tables (rule 5e). **Checking the quantity against what is left on the line is the
caller's job** (lane B's receiving locks the line and refuses an over-receipt before calling);
assets only refuses a quantity below one.

One licence per receipt line, with the received quantity; a later partial receipt of the same
line makes a new licence (its own date, cost and key), so each delivery stays traceable. The
receipt's ID is kept as `receipt_key`, unique per tenant with the line: the same receipt line
reaching here again returns the licence it already made, and two lines of one receipt each make
their own.

`licences_for_po` gives procurement's order page the licences received against an order.
"""

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import NoReturn

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import FieldError, ValidationFailed
from app.modules.assets.domain.licences import LicenceKind
from app.modules.assets.infra.models import SoftwareLicence, SoftwareLicenceType, SoftwareTitle
from app.modules.assets.service.assets import _require, _tenant
from app.modules.assets.service.licences import (
    PREFIX,
    LicenceNames,
    _licence_changed,
    ensure_licence_types,
    licence_names,
    sees_money,
)
from app.modules.assets.service.software import VIEW
from app.modules.identity_access import Subject
from app.modules.procurement import LicenceReceipt, LicenceRef
from app.shared.clock import system_clock
from app.shared.db.display_ids import next_display_id
from app.shared.history import Change, Source, record_changes
from app.shared.ids import new_id

RECEIVED_TYPE = "volume"  # the built-in type a received licence starts with (lane B, 12-17)
NO_TITLE = "software_licence_line_no_title"  # a software line naming no title (as lane B's B3)
TITLE_GONE = "software_licence_title_gone"  # its title was removed since the order was raised
OUT_OF_RANGE = "out_of_range"
FOR_PO_CAP = 200  # an order rarely has more than a few software lines (lane B, 12-17)
_RECORDED = (
    "title_id",
    "licence_type_id",
    "quantity",
    "acquired_on",
    "purchase_cost",
    "currency",
    "vendor_id",
    "cost_centre_id",
    "purchase_order_line_id",
)


@dataclass(frozen=True, slots=True)
class ReceivedLicence:
    """A licence a receipt made (or had made): for the receive dialog's links."""

    id: uuid.UUID
    display_id: str
    quantity: int


@dataclass(frozen=True, slots=True)
class PoLicences:
    """The licences received against an order, as the order's page shows them."""

    items: tuple[tuple[SoftwareLicence, LicenceNames], ...]
    more: bool  # there are more than FOR_PO_CAP: the page says "and more", never stops silently
    cost: bool  # the reader may see the purchase cost (D-164)


def _refuse(field: str, code: str) -> NoReturn:
    """A labelled field refusal (422), as the API's own validation gives."""
    raise ValidationFailed(
        errors=[FieldError(field=field, code=code, message_key=f"errors.field.{code}")]
    )


async def _received_type(session: AsyncSession) -> uuid.UUID:
    await ensure_licence_types(session)
    found = await session.scalar(
        select(SoftwareLicenceType.id).where(
            SoftwareLicenceType.system, SoftwareLicenceType.code == RECEIVED_TYPE
        )
    )
    if found is None:  # pragma: no cover - seeded just above
        msg = "the built-in volume licence type is missing"
        raise RuntimeError(msg)
    return found


async def receive_licences(  # noqa: PLR0913 - the receipt as procurement passes it (agreed port)
    session: AsyncSession,
    by: Subject,
    *,
    receipt_id: uuid.UUID,
    purchase_order_id: uuid.UUID,
    line_id: uuid.UUID,
    title_id: uuid.UUID | None,
    vendor_id: uuid.UUID | None,
    quantity: int,
    unit_cost: Decimal | None,
    currency: str | None,
    received_on: date | None = None,
    cost_centre_id: uuid.UUID | None = None,
    source: Source = "api",
) -> list[ReceivedLicence]:
    """One licence for one received software line (REQ-SAM-010 AC3), in the caller's transaction.

    `quantity` is what was received; the caller has checked it against what is left on the line.
    `title_id` is the line's software title: a line naming none is refused. `by` is the person
    receiving (history and audit name them; the licence is made whatever their software rights,
    as receiving is their job). Idempotent on `receipt_id`.
    """
    tenant = _tenant(session)
    # Receipt AND line (lane B's #1006 review): one receipt can hold several software lines.
    kept = await session.scalar(
        select(SoftwareLicence).where(
            SoftwareLicence.tenant_id == tenant,
            SoftwareLicence.receipt_key == str(receipt_id),
            SoftwareLicence.purchase_order_line_id == line_id,
        )
    )
    if kept is not None:  # the same receipt line again: what it already made
        return [ReceivedLicence(kept.id, kept.display_id, kept.quantity or 0)]
    if title_id is None:
        _refuse("purchase_order_line_id", NO_TITLE)
    if quantity < 1:
        _refuse("quantity", OUT_OF_RANGE)
    title = await session.scalar(
        select(SoftwareTitle.id).where(
            SoftwareTitle.id == title_id, SoftwareTitle.deleted_at.is_(None)
        )
    )
    if title is None:
        _refuse("purchase_order_line_id", TITLE_GONE)
    cost = None if unit_cost is None else (unit_cost * quantity).quantize(Decimal("0.01"))
    row = SoftwareLicence(
        id=new_id(),
        tenant_id=tenant,
        created_by=by.user_id,
        display_id=await next_display_id(session, PREFIX),
        title_id=title_id,
        licence_type_id=await _received_type(session),
        kind=LicenceKind.STANDARD.value,
        quantity=quantity,
        org_wide=True,
        acquired_on=received_on or system_clock.now().date(),
        purchase_cost=cost,
        currency=currency,
        vendor_id=vendor_id,
        cost_centre_id=cost_centre_id,
        purchase_order_line_id=line_id,
        purchase_order_id=purchase_order_id,
        receipt_key=str(receipt_id),
        key_count=0,
    )
    session.add(row)
    await session.flush()
    await record_changes(
        session,
        record_type="software_licence",
        record_id=row.id,
        version=row.version,
        kind="created",
        changes=[
            Change(f, None, _json(getattr(row, f)))
            for f in _RECORDED
            if getattr(row, f) is not None
        ],
        source=source,
    )
    await _licence_changed(session, row, "created", list(_RECORDED))
    return [ReceivedLicence(row.id, row.display_id, quantity)]


async def receive_from_po(
    session: AsyncSession, by: Subject, receipt: LicenceReceipt
) -> list[LicenceRef]:
    """`receive_licences` as procurement's registry calls it (its receipt in, its refs out)."""
    made = await receive_licences(
        session,
        by,
        receipt_id=receipt.receipt_id,
        purchase_order_id=receipt.purchase_order_id,
        line_id=receipt.line_id,
        title_id=receipt.title_id,
        vendor_id=receipt.vendor_id,
        quantity=receipt.quantity,
        unit_cost=receipt.unit_cost,
        currency=receipt.currency,
        cost_centre_id=receipt.cost_centre_id,
        source=receipt.source,
    )
    return [LicenceRef(m.id, m.display_id, m.quantity) for m in made]


def _json(value: object) -> object:
    if isinstance(value, uuid.UUID | date | Decimal):
        return str(value)
    return value


async def licences_for_po(
    session: AsyncSession, subject: Subject, purchase_order_id: uuid.UUID
) -> PoLicences:
    """The live licences received against an order, oldest first, named (lane B's order page).

    Needs `software.view` (refused otherwise); the cost only with the money right (D-164).
    """
    _require(subject, VIEW)
    found = list(
        await session.scalars(
            select(SoftwareLicence)
            .where(
                SoftwareLicence.purchase_order_id == purchase_order_id,
                SoftwareLicence.deleted_at.is_(None),
            )
            .order_by(SoftwareLicence.created_at, SoftwareLicence.id)
            .limit(FOR_PO_CAP + 1)
        )
    )
    shown = found[:FOR_PO_CAP]
    names = await licence_names(session, subject, shown)
    return PoLicences(
        items=tuple((row, names.get(row.id) or LicenceNames()) for row in shown),
        more=len(found) > FOR_PO_CAP,
        cost=sees_money(subject),
    )


__all__ = [
    "FOR_PO_CAP",
    "RECEIVED_TYPE",
    "PoLicences",
    "ReceivedLicence",
    "licences_for_po",
    "receive_from_po",
    "receive_licences",
]
