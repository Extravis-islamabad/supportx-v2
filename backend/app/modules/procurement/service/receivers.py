"""Where a received purchase order line goes in another module (WP-065 L3, lane B's B3).

Assets already imports procurement (vendors, contract items), so procurement can't import
assets: a module that makes records from a receipt registers its receiver here at import, as
contracts' item resolvers do. Receiving calls it in-process, inside its own transaction (all or
none), and passes everything the record needs, so the receiver never reads procurement's tables
(rule 5e). With none registered, receiving refuses the line; it never skips it silently.

Added by lane A for L3, with lane B's OK (rule 8, 2026-12-17): only the receipt's shape, the
answer's shape and the registry.

PO-PRODUCT-CHECK: the same module also registers a product check per line kind, so a purchase
order line refuses a wrong product when it is saved, not only when it is received (where the
line would be stuck once ordered). A check gets the IDs a save names and returns the subset that
exist in the tenant (the RLS session), aren't deleted, are visible to the Subject and are usable
on a purchase order. Assets' semantics (lane A): an asset product exists, isn't deleted, isn't
hidden from purchase orders and is an asset-kind type; a consumable is a live consumable
product; software is a live, not-retired title. Saving calls each kind's check once per save
with only the new or changed products (an unchanged product on an existing line stays, even if
since hidden or retired, as `vendor_problem`'s `current`), PORT_BATCH IDs per call. With no check
registered for a kind, its products are not checked (receiving still refuses a wrong one).
"""

import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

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


@dataclass(frozen=True, slots=True)
class AssetReceipt:
    """One received asset line (B3-1; lane A's asset receiver makes one asset per unit).

    `quantity` is checked by receiving against what is open; `serials` are at most `quantity`,
    trimmed and never repeated in the receipt, applied in order (the rest get none). A serial
    already used by an asset is the receiver's field error ("serials", asset_serial_taken,
    {serial}), which rolls back the whole receipt. `site_id` may be None (the asset gets no site).
    """

    receipt_id: uuid.UUID
    purchase_order_id: uuid.UUID
    purchase_order_display_id: str
    line_id: uuid.UUID
    product_id: uuid.UUID | None
    quantity: int
    unit_cost: Decimal | None
    currency: str | None
    vendor_id: uuid.UUID | None
    cost_centre_id: uuid.UUID | None
    site_id: uuid.UUID | None
    serials: tuple[str, ...] = ()
    source: Source = "api"


@dataclass(frozen=True, slots=True)
class AssetRef:
    """An asset a receipt made, for the receive dialog's links."""

    id: uuid.UUID
    tag: str | None  # an asset may have no tag (lane A's #1008 review)
    serial: str | None


@dataclass(frozen=True, slots=True)
class ConsumableReceipt:
    """One received consumable line: stock rises at the site (lane A's receiver).

    `consumable_id` is the line's product (a consumable line names the consumable itself).
    `site_id` is always set: receiving refuses a consumable line without one.
    """

    receipt_id: uuid.UUID
    purchase_order_id: uuid.UUID
    purchase_order_display_id: str
    line_id: uuid.UUID
    consumable_id: uuid.UUID | None
    quantity: Decimal
    unit_cost: Decimal | None
    site_id: uuid.UUID
    source: Source = "api"


@dataclass(frozen=True, slots=True)
class ConsumableRef:
    """The stock movement a receipt made."""

    consumable_id: uuid.UUID
    movement_id: uuid.UUID
    quantity: Decimal


AssetReceiver = Callable[[AsyncSession, Subject, AssetReceipt], Awaitable[list[AssetRef]]]
ConsumableReceiver = Callable[
    [AsyncSession, Subject, ConsumableReceipt], Awaitable[list[ConsumableRef]]
]
_ASSET_RECEIVER: list[AssetReceiver] = []
_CONSUMABLE_RECEIVER: list[ConsumableReceiver] = []


def register_asset_receiver(receiver: AssetReceiver) -> None:
    """Called once at import by assets (0277)."""
    _ASSET_RECEIVER[:] = [receiver]


def asset_receiver() -> AssetReceiver | None:
    """The registered receiver, or None (receiving then only counts asset lines, and says so)."""
    return _ASSET_RECEIVER[0] if _ASSET_RECEIVER else None


def register_consumable_receiver(receiver: ConsumableReceiver) -> None:
    """Called once at import by assets (0277)."""
    _CONSUMABLE_RECEIVER[:] = [receiver]


def consumable_receiver() -> ConsumableReceiver | None:
    """The registered receiver, or None (receiving then only counts consumable lines)."""
    return _CONSUMABLE_RECEIVER[0] if _CONSUMABLE_RECEIVER else None


ProductKind = Literal["asset", "consumable", "software"]
# (session, subject, ids) -> the IDs among them that may be ordered on a line of that kind.
ProductCheck = Callable[
    [AsyncSession, Subject, Sequence[uuid.UUID]], Awaitable[frozenset[uuid.UUID]]
]
_PRODUCT_CHECKS: dict[ProductKind, ProductCheck] = {}


def register_product_check(kind: ProductKind, check: ProductCheck) -> None:
    """Called once at import by the module that keeps the kind's products (assets)."""
    _PRODUCT_CHECKS[kind] = check


def product_check(kind: ProductKind) -> ProductCheck | None:
    """The kind's registered check, or None (the kind's products are then not checked)."""
    return _PRODUCT_CHECKS.get(kind)


__all__ = [
    "AssetReceipt",
    "AssetReceiver",
    "AssetRef",
    "ConsumableReceipt",
    "ConsumableReceiver",
    "ConsumableRef",
    "LicenceReceipt",
    "LicenceReceiver",
    "LicenceRef",
    "ProductCheck",
    "ProductKind",
    "asset_receiver",
    "consumable_receiver",
    "licence_receiver",
    "product_check",
    "register_asset_receiver",
    "register_consumable_receiver",
    "register_licence_receiver",
    "register_product_check",
]
