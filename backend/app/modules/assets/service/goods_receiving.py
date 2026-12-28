"""Assets and consumable stock received from a purchase order line (WP-065, migration 0277).

Procurement's receiving (lane B's B3-1) hands each received asset line and consumable line to the
receivers assets registers at import (`register_asset_receiver`, `register_consumable_receiver`:
procurement can't import assets, which imports procurement). They run inside receiving's own
transaction, so the receipt and what it made commit or roll back together, and every record's
event goes out through the same outbox.

Procurement passes everything a record needs (rule 5e): assets never reads procurement's tables.
Receiving is procurement's job, rights-checked there, so the records are made whatever the
receiver's asset rights or site scope, as a received licence is (L3).

- A line naming no catalogue product (free text) makes nothing: the receiver returns no refs and
  receiving reports the line "counted", as before 0277. A product that is not an asset (or a
  consumable that is gone) is refused.
- An asset line makes one asset per unit, in the default in-stock state, with its tag, the line's
  product, unit cost and currency, the order, the vendor, the cost centre and the receipt's site.
  `serials` (at most the quantity, as receiving checks) go to the first units in order. A serial
  another asset holds refuses the whole receipt (`serials` / `asset_serial_taken` {serial}).
- A consumable line raises the stock at the receipt's site by the quantity: one "receive"
  movement on the consumable's ledger, at the line's unit cost.

Idempotent: the same receipt line again returns what it made, never a second set (the receipt
AND the line, the #1006 lesson; per unit for assets). Field errors name the receipt's own fields
(`product_id`, `serials`, `site_id`, ...); receiving puts them under the line (`lines.N.`).
"""

import uuid
from collections.abc import Awaitable, Callable, Mapping
from decimal import Decimal
from functools import partial
from typing import Any, NoReturn, TypeVar

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import FieldError, ValidationFailed
from app.modules.assets.domain.catalogue import AssetTypeKind
from app.modules.assets.infra.models import (
    Asset,
    AssetConsumable,
    AssetConsumableMovement,
    AssetProduct,
    AssetProductType,
)
from app.modules.assets.service import assets as asset_service
from app.modules.assets.service import consumables as consumable_service
from app.modules.identity_access import Subject
from app.modules.organization import base_currency
from app.modules.procurement import AssetReceipt, AssetRef, ConsumableReceipt, ConsumableRef
from app.shared.clock import system_clock

NOT_ASSET = "receipt_not_asset_product"  # the line's product is gone, or not an asset kind
NOT_CONSUMABLE = "receipt_not_consumable"  # the line names no live consumable
SERIAL_TAKEN = "asset_serial_taken"  # agreed with lane B: field "serials", params {serial}
BATCH_REQUIRED = "asset_batch_required"  # a lot-tracked consumable needs its lot (consumables')
OUT_OF_RANGE = "out_of_range"
TOO_MANY = "receipt_too_many_assets"
# One full asset per unit, synchronously, under the order's row lock: a 5,000-laptop delivery
# would time out holding it (lane B's #1009 review). The bulk rule's 1,000 (§10); the rest goes
# in another receipt.
ASSET_UNITS_MAX = 1000

T = TypeVar("T")


def _refuse(field: str, code: str, **params: str | float | bool | None) -> NoReturn:
    raise ValidationFailed(
        errors=[
            FieldError(field=field, code=code, message_key=f"errors.field.{code}", params=params)
        ]
    )


async def _plain_fields(made: Callable[[], Awaitable[T]]) -> T:
    """Assets' own refusals name `body.<field>`; a receipt's name the receipt's field."""
    try:
        return await made()
    except ValidationFailed as refused:
        raise ValidationFailed(
            errors=[
                e.model_copy(update={"field": e.field.removeprefix("body.")})
                for e in refused.errors
            ]
        ) from refused


async def _asset_product(session: AsyncSession, product_id: uuid.UUID | None) -> AssetProduct:
    if product_id is None:
        _refuse("product_id", NOT_ASSET)
    row = (
        await session.execute(
            select(AssetProduct, AssetProductType.kind)
            .join(AssetProductType, AssetProductType.id == AssetProduct.product_type_id)
            .where(AssetProduct.id == product_id, AssetProduct.deleted_at.is_(None))
        )
    ).first()
    if row is None or row.kind != AssetTypeKind.ASSET:
        _refuse("product_id", NOT_ASSET)
    product: AssetProduct = row[0]
    return product


async def _serials_free(session: AsyncSession, serials: tuple[str, ...]) -> None:
    """Any serial an asset already holds (trash too, as assets' own check) refuses the receipt."""
    if not serials:
        return
    held = await session.scalar(
        select(Asset.serial_number)
        .where(func.lower(Asset.serial_number).in_([s.lower() for s in serials]))
        .limit(1)
    )
    if held is not None:
        _refuse("serials", SERIAL_TAKEN, serial=held)


async def receive_assets(
    session: AsyncSession, by: Subject, receipt: AssetReceipt
) -> list[AssetRef]:
    """One asset per received unit of an asset line, in the caller's transaction (idempotent)."""
    key = str(receipt.receipt_id)
    kept = list(
        await session.scalars(
            select(Asset)
            .where(Asset.receipt_key == key, Asset.purchase_order_line_id == receipt.line_id)
            .order_by(Asset.receipt_unit)
        )
    )
    if kept:  # the same receipt line again: what it already made
        return [AssetRef(a.id, a.tag, a.serial_number) for a in kept]
    if receipt.product_id is None:  # free text, no catalogue product: nothing to make an asset of
        return []  # receiving then says "counted" for the line
    if receipt.quantity < 1:
        _refuse("quantity", OUT_OF_RANGE)
    if receipt.quantity > ASSET_UNITS_MAX:
        _refuse("quantity", TOO_MANY, max=ASSET_UNITS_MAX)
    product = await _asset_product(session, receipt.product_id)
    await _serials_free(session, receipt.serials)
    today = system_clock.now().date()
    base = await base_currency(session)
    priced = receipt.unit_cost is not None and (receipt.currency or base).upper() == base
    made: list[AssetRef] = []
    for unit in range(1, receipt.quantity + 1):
        serial = receipt.serials[unit - 1] if unit <= len(receipt.serials) else None
        values: dict[str, Any] = {
            "name": product.name,
            "product_id": product.id,
            "serial_number": serial,
            "vendor_id": receipt.vendor_id,
            "site_id": receipt.site_id,
            "purchase_order_id": receipt.purchase_order_id,
            # D-253 (Haider 12-26): the price only in the tenant's base currency. An order in
            # another currency makes the assets unpriced, in that currency, so the asset says
            # "Bought in USD: enter the price in PKR"; the receipt keeps the order's amount.
            "purchase_price": receipt.unit_cost if priced else None,
            "currency": receipt.currency if receipt.unit_cost is not None else None,
            "acquired_on": today,
            "cost_centre_id": receipt.cost_centre_id,
        }
        columns: Mapping[str, Any] = {
            "receipt_key": key,
            "purchase_order_line_id": receipt.line_id,
            "receipt_unit": unit,
        }
        row = await _plain_fields(
            partial(
                asset_service._create,  # noqa: SLF001 - this module's own service
                session,
                by,
                {k: v for k, v in values.items() if v is not None},
                source=receipt.source,
                scoped=False,
                receipt=columns,
            )
        )
        made.append(AssetRef(row.id, row.tag, row.serial_number))
    return made


async def receive_stock(
    session: AsyncSession, by: Subject, receipt: ConsumableReceipt
) -> list[ConsumableRef]:
    """Stock up at the receipt's site for a consumable line, in the caller's transaction."""
    key = str(receipt.receipt_id)
    kept = await session.scalar(
        select(AssetConsumableMovement).where(
            AssetConsumableMovement.receipt_key == key,
            AssetConsumableMovement.purchase_order_line_id == receipt.line_id,
        )
    )
    if kept is not None:  # the same receipt line again
        return [ConsumableRef(kept.consumable_id, kept.id, kept.quantity)]
    if receipt.consumable_id is None:  # free text: no consumable to stock up
        return []  # receiving then says "counted" for the line
    if receipt.quantity <= 0:
        _refuse("quantity", OUT_OF_RANGE)
    consumable = None
    if receipt.consumable_id is not None:
        consumable = await session.scalar(
            select(AssetConsumable).where(
                AssetConsumable.id == receipt.consumable_id, AssetConsumable.deleted_at.is_(None)
            )
        )
    if consumable is None:
        _refuse("consumable_id", NOT_CONSUMABLE)
    if consumable.batch_tracked:  # a lot number is needed; the receipt carries none (yet)
        _refuse("consumable_id", BATCH_REQUIRED)
    movement = await _plain_fields(
        partial(
            consumable_service._received,  # noqa: SLF001 - this module's own service
            session,
            by,
            consumable,
            site_id=receipt.site_id,
            quantity=Decimal(receipt.quantity),
            unit_cost=receipt.unit_cost,
            receipt={"receipt_key": key, "purchase_order_line_id": receipt.line_id},
        )
    )
    return [ConsumableRef(consumable.id, movement.id, movement.quantity)]


__all__ = ["ASSET_UNITS_MAX", "receive_assets", "receive_stock"]
