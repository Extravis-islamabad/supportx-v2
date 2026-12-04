"""An asset's figures: cost totals, depreciation settings in effect, book value (WP-049b s2).

`figures` works them out afresh from the asset, its product, its cost lines and its disposal,
with the rules of `domain/financials.py`. The record page always reads them this way.

`refresh` keeps `asset_valuations` (what reports group by cost centre, REQ-AST-038 AC2) in step:
called in the transaction of every save that changes an asset's money, and from a daily sweep,
since book values move with time and a product's depreciation defaults reach its assets there.
No person edits a valuation; it carries no version and no history (it is derived).
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, tzinfo
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import SESSION_TENANT_KEY, Database
from app.core.logging import get_logger
from app.core.tenancy import TenantContext
from app.modules.assets.domain.financials import (
    DEFAULT_FACTOR,
    CostSummary,
    ResolvedTerms,
    ScheduleYear,
    Terms,
    book_value,
    resolve,
    schedule,
    summarize,
)
from app.modules.assets.infra.models import (
    Asset,
    AssetCost,
    AssetDisposal,
    AssetProduct,
    AssetProductType,
    AssetSettings,
    AssetValuation,
)
from app.modules.assets.service.memo import memo
from app.modules.organization import regional_defaults
from app.shared.clock import system_clock
from app.shared.db.deferred import deferred
from app.shared.tenants import Keep, each_tenant

log = get_logger(__name__)

# The asset fields whose change moves its figures (a save of one refreshes its valuation).
VALUED_FIELDS = frozenset(
    {
        "purchase_price",
        "purchase_tax",
        "acquired_on",
        "product_id",
        "depreciation_method",
        "useful_life_years",
        "salvage_value",
        "deleted",
    }
)
SWEEP_BATCH = 500


def _zone(name: str | None) -> tzinfo:
    if not name:
        return UTC
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):  # checked when saved; never fail a valuation
        return UTC


async def today(session: AsyncSession) -> date:
    """Today in the tenant's time zone (its setting; UTC when it has none).

    Accounting periods are local: a Karachi tenant's month ends at midnight in Karachi, not five
    hours later, so book values, their month proration and the daily valuation follow this day.
    """
    known = memo(session)  # read once per transaction (S4c: an import values every asset)
    if "time_zone" not in known:
        known["time_zone"] = (await regional_defaults(session, None)).time_zone
    zone: str | None = known["time_zone"]
    return system_clock.now().astimezone(_zone(zone)).date()


@dataclass(frozen=True, slots=True)
class Figures:
    """Everything the Financials tab shows, worked out now."""

    summary: CostSummary
    purchase_known: bool
    terms: ResolvedTerms
    starts_on: date | None
    book_value: Decimal | None  # None while no purchase cost is known
    schedule: list[ScheduleYear]
    on: date


async def _purchase(session: AsyncSession, row: Asset) -> Decimal | None:
    """Price plus tax, or the price alone where the tenant's cost excludes tax (D-141)."""
    if row.purchase_price is None and row.purchase_tax is None:
        return None
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    settings = await session.get(AssetSettings, tenant)
    with_tax = settings is None or settings.cost_includes_tax
    tax = (row.purchase_tax or Decimal(0)) if with_tax else Decimal(0)
    return (row.purchase_price or Decimal(0)) + tax


async def lines_of(session: AsyncSession, asset_id: uuid.UUID) -> list[AssetCost]:
    """The asset's live cost lines, oldest first."""
    return list(
        await session.scalars(
            select(AssetCost)
            .where(AssetCost.asset_id == asset_id, AssetCost.deleted_at.is_(None))
            .order_by(AssetCost.incurred_on, AssetCost.id)
        )
    )


async def figures(
    session: AsyncSession,
    row: Asset,
    *,
    on: date | None = None,
    lines: list[AssetCost] | None = None,
    new: bool = False,
) -> Figures:
    """The asset's totals, depreciation in effect and book value on `on` (today).

    `new`: the asset was made in this transaction, so it has no cost lines or disposal to read.
    """
    on = on or await today(session)
    if new:
        lines = []
    lines = await lines_of(session, row.id) if lines is None else lines
    purchase = await _purchase(session, row)
    disposal = None if new else await session.scalar(
        select(AssetDisposal.cost).where(
            AssetDisposal.asset_id == row.id, AssetDisposal.deleted_at.is_(None)
        )
    )  # fmt: skip
    # The disposal record's own cost (REQ-AST-017) is the only disposal cost: counted once.
    summary = summarize(purchase, [line.amount for line in lines], disposal)
    product = await session.get(AssetProduct, row.product_id)
    terms = resolve(
        asset_method=row.depreciation_method,
        asset_life=row.useful_life_years,
        asset_salvage=row.salvage_value,
        product_method=None if product is None else product.depreciation_method,
        product_life=None if product is None else product.useful_life_years,
        product_salvage=None if product is None else product.salvage_value,
    )
    kind = await session.get(AssetProductType, row.product_type_id)
    applied = Terms(
        method=terms.method,
        cost=purchase or Decimal(0),
        starts_on=row.acquired_on,
        life_years=terms.life_years,
        salvage=terms.salvage or Decimal(0),
        # Declining balance's factor is the product type's (D-157; 2 unless it sets one).
        factor=DEFAULT_FACTOR if kind is None else kind.depreciation_factor,
    )
    return Figures(
        summary=summary,
        purchase_known=purchase is not None,
        terms=terms,
        starts_on=row.acquired_on,
        book_value=None if purchase is None else book_value(applied, on),
        schedule=schedule(applied) if purchase is not None else [],
        on=on,
    )


async def refresh(
    session: AsyncSession, row: Asset, *, on: date | None = None, new: bool = False
) -> None:
    """Write the asset's valuation as it is now (in the caller's transaction; `new`: figures)."""
    found = await figures(session, row, on=on, new=new)
    values = {
        "book_value": found.book_value,
        "total_cost": found.summary.total,
        "valued_on": found.on,
    }
    if new and (buffer := deferred(session)) is not None:
        # An asset made in this transaction has no valuation to update: a plain insert, one for
        # the whole import batch (step B). Existing assets keep the upsert below, at once.
        buffer.add_values(
            AssetValuation.__table__, {"tenant_id": row.tenant_id, "asset_id": row.id, **values}
        )
        return
    statement = insert(AssetValuation).values(tenant_id=row.tenant_id, asset_id=row.id, **values)
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=[AssetValuation.tenant_id, AssetValuation.asset_id],
            set_={**values, "updated_at": func.now()},
        )
    )


async def refresh_stale(session: AsyncSession, *, on: date | None = None) -> int:
    """Value up to SWEEP_BATCH live assets not valued on `on` (the tenant's today) yet."""
    on = on or await today(session)
    stale = (
        select(Asset)
        .outerjoin(AssetValuation, AssetValuation.asset_id == Asset.id)
        .where(
            Asset.deleted_at.is_(None),
            or_(AssetValuation.asset_id.is_(None), AssetValuation.valued_on < on),
        )
        .order_by(Asset.id)
        .limit(SWEEP_BATCH)
    )
    rows = list(await session.scalars(stale))
    for row in rows:
        await refresh(session, row, on=on)
    return len(rows)


# ADR-055 (D-201): book values are derived, kept consistent.
WHEN_READ_ONLY = Keep("D-201: derived book values follow the calendar (consistency)")


async def valuation_sweep(database: Database, settings: Settings) -> None:
    """Each tenant's assets valued once a day, its own day (RLS: app.tenant_id set), in batches."""
    del settings
    started = datetime.now(UTC)
    async for tenant in each_tenant(
        database, purpose="assets__valuations", when_read_only=WHEN_READ_ONLY
    ):
        total = 0
        while True:
            async with database.tenant_session(TenantContext(tenant)) as session:
                count = await refresh_stale(session)
            total += count
            if count < SWEEP_BATCH:
                break
        if total:
            log.info("asset_valuations_refreshed", tenant_id=str(tenant), assets=total)
    log.debug("asset_valuation_sweep_done", seconds=(datetime.now(UTC) - started).seconds)
