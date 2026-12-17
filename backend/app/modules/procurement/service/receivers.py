"""Where a received purchase order line goes in another module (WP-065 L3, lane B's B3).

Assets already imports procurement (vendors, contract items), so procurement can't import
assets: a module that makes records from a receipt registers its receiver here at import, as
contracts' item resolvers do. Receiving calls it in-process, inside its own transaction (all or
none), and passes everything the record needs, so the receiver never reads procurement's tables
(rule 5e). With none registered, receiving refuses the line; it never skips it silently.

Added by lane A for L3, with lane B's OK (rule 8, 2026-12-17): only the receipt's shape, the
answer's shape and the registry.
"""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.identity_access import Subject
from app.shared.history import Source


@dataclass(frozen=True, slots=True)
class LicenceReceipt:
    """One received software line, as receiving passes it (the port agreed on 2026-12-17).

    `quantity` is what was received; checking it against what is left on the line is
    receiving's job, before the call. `title_id` is the line's software title (its product).
    """

    receipt_id: uuid.UUID
    purchase_order_id: uuid.UUID
    purchase_order_display_id: str
    line_id: uuid.UUID
    title_id: uuid.UUID | None
    vendor_id: uuid.UUID | None
    quantity: int
    unit_cost: Decimal | None
    currency: str | None
    cost_centre_id: uuid.UUID | None = None
    # Where the receiving came from (the console, the API): the licence's history says so
    # (lane B's #1006 note).
    source: Source = "api"


@dataclass(frozen=True, slots=True)
class LicenceRef:
    """A licence a receipt made, for the receive dialog's links."""

    id: uuid.UUID
    display_id: str
    quantity: int


LicenceReceiver = Callable[[AsyncSession, Subject, LicenceReceipt], Awaitable[list[LicenceRef]]]
_LICENCE_RECEIVER: list[LicenceReceiver] = []


def register_licence_receiver(receiver: LicenceReceiver) -> None:
    """Called once at import by the module that keeps licences (assets)."""
    _LICENCE_RECEIVER[:] = [receiver]


def licence_receiver() -> LicenceReceiver | None:
    """The registered receiver, or None (receiving then refuses a software line)."""
    return _LICENCE_RECEIVER[0] if _LICENCE_RECEIVER else None


__all__ = [
    "LicenceReceipt",
    "LicenceReceiver",
    "LicenceRef",
    "licence_receiver",
    "register_licence_receiver",
]
