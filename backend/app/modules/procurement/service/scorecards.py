"""Vendor scorecards (WP-065 B8, D-229; REQ-PUR-022): computed into snapshots, then read.

**Computing** (`compute_scorecards`): nightly for every active vendor (`scorecard_sweep`, the
first hourly run after the tenant's midnight) and on demand for one vendor (`refresh_vendor`,
`vendors.manage`). Each run works out all three periods per vendor (domain/scorecards.py),
overwrites the vendor's three rows, and writes `procurement.vendor_scorecard.computed` to the
outbox in the same transaction (rule b). What each measure reads:

- on-time delivery: receipt lines (B3) of the vendor's orders, taken in during the period,
  against the order's needed-by date; orders without one are left out;
- spend: the vendor's invoices (B5) received in the period that are `matched` or `accepted`
  (a flagged or disputed one is not yet owed), on orders in the tenant's base currency (D-253:
  nothing is converted); those on orders in another currency are counted apart
  (`spend_excluded`), never silently left out;
- incidents and SLA: through work_items' `incident_counts_by_group` (registered here, rule e),
  on the items the vendor covers in each month: its live assets (through assets' port) and the
  items of its contracts in force that month (not draft or cancelled; starts on or before the
  month's last day, ends on or after its first).

**Reading** needs `vendors.view`; spend only with `purchase_orders.view_costs` (D-164), else it
is null and `spend_hidden`. Inactive vendors are left out of the list unless asked for.
"""

import uuid
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, tzinfo
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import SESSION_TENANT_KEY, Database
from app.core.errors import Conflict, NotFound, PermissionDenied
from app.core.logging import get_logger
from app.core.tenancy import TenantContext
from app.modules.identity_access import Subject
from app.modules.organization import base_currency
from app.modules.procurement.domain import contract_sla as sla_rules
from app.modules.procurement.domain import scorecards as rules
from app.modules.procurement.domain.contracts import ContractStatus
from app.modules.procurement.domain.invoices import MatchState
from app.modules.procurement.domain.scorecards import (
    PERIODS,
    Delivery,
    Incidents,
    Measures,
    ScorecardPeriod,
    Tally,
    Window,
)
from app.modules.procurement.events import VendorScorecardComputed
from app.modules.procurement.infra.models import (
    Contract,
    ContractItem,
    PoInvoice,
    PoReceipt,
    PoReceiptLine,
    PurchaseOrder,
    Vendor,
    VendorScorecard,
)
from app.modules.procurement.service.contracts import get_contract, tenant_zone
from app.modules.procurement.service.purchase_orders import VIEW_COSTS
from app.modules.procurement.service.scorecard_ports import (
    ITEMS_PER_CALL,
    ItemRef,
    incident_counts,
    vendor_assets,
)
from app.modules.procurement.service.ticket_times_port import TicketTimes, ticket_times
from app.modules.procurement.service.vendors import MANAGE, VIEW
from app.shared.api.filters import FieldType, FilterField, ResourceFields
from app.shared.events import record_event
from app.shared.ids import new_id
from app.shared.tenants import PausedCategory, Skip, each_tenant

log = get_logger(__name__)

REFRESH = MANAGE  # recomputing on demand: whoever keeps vendors (vendors.manage)
# On demand at most once a minute per vendor: a recompute reads a year and more of records.
REFRESH_AFTER = timedelta(seconds=60)
_COUNTED_INVOICES = (MatchState.MATCHED.value, MatchState.ACCEPTED.value)
_NOT_IN_FORCE = (ContractStatus.DRAFT.value, ContractStatus.CANCELED.value)
_UPSERT_BATCH = 300  # rows per INSERT .. ON CONFLICT (3 per vendor)

# The scorecards list: sort by the vendor's name or a measure of the chosen period; filter on the
# name. Lane C's vendor fields (kind, categories, from 9 Jan) join this allowlist as filters.
SCORECARD_FIELDS = ResourceFields(
    name="vendor_scorecards",
    fields={
        "name": FilterField(Vendor.name, FieldType.STRING, sortable=True),
        "on_time_pct": FilterField(VendorScorecard.on_time_pct, FieldType.DECIMAL, sortable=True),
        "sla_pct": FilterField(VendorScorecard.sla_pct, FieldType.DECIMAL, sortable=True),
        "incidents_total": FilterField(
            VendorScorecard.incidents_total, FieldType.INTEGER, sortable=True
        ),
        "spend": FilterField(VendorScorecard.spend, FieldType.DECIMAL, sortable=True),
    },
    id_column=Vendor.id,
    default_sort=("name",),
)
MONEY_FIELDS = frozenset({"spend"})


def _require(subject: Subject, permission: str) -> None:
    if not subject.holds(permission):
        raise PermissionDenied(params={"permission": permission})


def may_see_spend(subject: Subject) -> bool:
    """Spend is money: purchase_orders.view_costs (D-164)."""
    return subject.holds(VIEW_COSTS)


def money_withheld(subject: Subject) -> frozenset[str]:
    """The fields a reader may not filter or sort on (the list's `exclude_for`)."""
    return frozenset() if may_see_spend(subject) else MONEY_FIELDS


# --- computing ----------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _CoveredBy:
    """One contract's covered item, with the contract's dates (in force in a month or not)."""

    starts_on: date
    ends_on: date | None
    item: ItemRef


def _tenant(session: AsyncSession) -> uuid.UUID:
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    return tenant


async def _vendors(
    session: AsyncSession, vendor_ids: Sequence[uuid.UUID] | None
) -> list[uuid.UUID]:
    """Every active live vendor, or the live ones among `vendor_ids` (active or not)."""
    statement = select(Vendor.id).where(Vendor.deleted_at.is_(None)).order_by(Vendor.id)
    if vendor_ids is None:
        statement = statement.where(Vendor.is_active)
    else:
        statement = statement.where(Vendor.id.in_(set(vendor_ids)))
    return list(await session.scalars(statement))


async def _deliveries(
    session: AsyncSession, vendors: Sequence[uuid.UUID], span: Window
) -> dict[uuid.UUID, list[Delivery]]:
    """The vendors' receipt lines taken in during `span`, on orders with a needed-by date."""
    rows = await session.execute(
        select(
            PurchaseOrder.vendor_id,
            PurchaseOrder.id,
            PoReceipt.received_at,
            PurchaseOrder.needed_by,
        )
        .select_from(PoReceiptLine)
        .join(PoReceipt, PoReceipt.id == PoReceiptLine.receipt_id)
        .join(PurchaseOrder, PurchaseOrder.id == PoReceipt.purchase_order_id)
        .where(
            PurchaseOrder.vendor_id.in_(vendors),
            PurchaseOrder.deleted_at.is_(None),
            PurchaseOrder.needed_by.is_not(None),
            PoReceipt.deleted_at.is_(None),
            PoReceiptLine.deleted_at.is_(None),
            PoReceipt.received_at >= span.start,
            PoReceipt.received_at < span.end,
        )
    )
    found: dict[uuid.UUID, list[Delivery]] = defaultdict(list)
    for vendor, order, received_at, needed_by in rows:
        found[vendor].append(Delivery(order, received_at, needed_by))
    return found


async def _invoices(
    session: AsyncSession, vendors: Sequence[uuid.UUID], span: Window, currency: str
) -> dict[uuid.UUID, list[tuple[date, Decimal | None]]]:
    """The vendors' counted invoices received in `span`'s days, with their amounts.

    The amount is None for an invoice on an order in another currency: counted apart, never
    converted (D-253).
    """
    first, last = span.start.date(), span.end.date()
    rows = await session.execute(
        select(
            PurchaseOrder.vendor_id,
            PoInvoice.received_on,
            PoInvoice.amount,
            PurchaseOrder.currency == currency,
        )
        .select_from(PoInvoice)
        .join(PurchaseOrder, PurchaseOrder.id == PoInvoice.purchase_order_id)
        .where(
            PurchaseOrder.vendor_id.in_(vendors),
            PurchaseOrder.deleted_at.is_(None),
            PoInvoice.deleted_at.is_(None),
            PoInvoice.match_state.in_(_COUNTED_INVOICES),
            PoInvoice.received_on >= first,
            PoInvoice.received_on <= last,
        )
    )
    found: dict[uuid.UUID, list[tuple[date, Decimal | None]]] = defaultdict(list)
    for vendor, received_on, amount, in_base in rows:
        found[vendor].append((received_on, amount if in_base else None))
    return found


async def _contract_items(
    session: AsyncSession, vendors: Sequence[uuid.UUID], span: Window
) -> dict[uuid.UUID, list[_CoveredBy]]:
    """The items the vendors' contracts cover, for contracts in force at some point of `span`."""
    first, last = span.start.date(), span.end.date()
    rows = await session.execute(
        select(
            Contract.vendor_id,
            Contract.starts_on,
            Contract.ends_on,
            ContractItem.kind,
            ContractItem.item_id,
        )
        .select_from(ContractItem)
        .join(Contract, Contract.id == ContractItem.contract_id)
        .where(
            Contract.vendor_id.in_(vendors),
            Contract.deleted_at.is_(None),
            Contract.status.not_in(_NOT_IN_FORCE),
            Contract.starts_on <= last,
            or_(Contract.ends_on.is_(None), Contract.ends_on >= first),
        )
    )
    found: dict[uuid.UUID, list[_CoveredBy]] = defaultdict(list)
    for vendor, starts_on, ends_on, kind, item in rows:
        ref: ItemRef = ("asset", item) if kind == "asset" else ("ci", item)
        found[vendor].append(_CoveredBy(starts_on, ends_on, ref))
    return found


def _in_force(covered: _CoveredBy, window: Window, zone: tzinfo) -> bool:
    """Whether the contract runs on any day of the window (its days in the tenant's zone)."""
    first = window.start.astimezone(zone).date()
    last = (window.end - timedelta(microseconds=1)).astimezone(zone).date()
    return covered.starts_on <= last and (covered.ends_on is None or covered.ends_on >= first)


def _groups(
    vendors: Sequence[uuid.UUID],
    assets: Mapping[uuid.UUID, Sequence[uuid.UUID]],
    contracts: Mapping[uuid.UUID, Sequence[_CoveredBy]],
    window: Window,
    zone: tzinfo,
) -> dict[uuid.UUID, list[ItemRef]]:
    """Each vendor's covered items in one month: its assets and its contracts' items, once."""
    groups: dict[uuid.UUID, list[ItemRef]] = {}
    for vendor in vendors:
        items: dict[ItemRef, None] = {("asset", a): None for a in assets.get(vendor, ())}
        for covered in contracts.get(vendor, ()):
            if _in_force(covered, window, zone):
                items[covered.item] = None
        groups[vendor] = list(items)
    return groups


async def _incidents(
    session: AsyncSession, groups: Mapping[uuid.UUID, Sequence[ItemRef]], window: Window
) -> dict[uuid.UUID, Incidents | None]:
    """Each vendor's incidents in the window, vendors batched under the port's item bound.

    A vendor with no items has none (no call). A vendor with more items than one call may carry
    gets None ("no data"), never a partial count.
    """
    count = incident_counts()
    found: dict[uuid.UUID, Incidents | None] = {}
    batch: dict[uuid.UUID, Sequence[ItemRef]] = {}
    size = 0

    async def flush() -> None:
        nonlocal batch, size
        if batch:
            for vendor, tally in (await count(session, batch, window.start, window.end)).items():
                found[vendor] = Incidents(
                    tally.total, tally.resolved, tally.with_sla, tally.resolved_within_sla
                )
        batch, size = {}, 0

    for vendor, items in groups.items():
        if not items:
            found[vendor] = Incidents()
        elif len(items) > ITEMS_PER_CALL:
            log.warning("vendor_scorecard_too_many_items", vendor_id=str(vendor), items=len(items))
            found[vendor] = None
        else:
            if size + len(items) > ITEMS_PER_CALL:
                await flush()
            batch[vendor] = items
            size += len(items)
    await flush()
    return found


# --- contract service targets (B8, 9014; lane B's contract-SLA plan §3-§5) --------------------

_Linked = dict[uuid.UUID, list[tuple[uuid.UUID, sla_rules.Targets]]]


async def _target_contracts(session: AsyncSession, vendors: Sequence[uuid.UUID]) -> _Linked:
    """Each vendor's live contracts with their targets (any status: a link is what counts)."""
    found: _Linked = defaultdict(list)
    for start in range(0, len(vendors), _UPSERT_BATCH):
        rows = await session.execute(
            select(
                Contract.id,
                Contract.vendor_id,
                Contract.response_target_hours,
                Contract.resolution_target_hours,
            ).where(
                Contract.vendor_id.in_(vendors[start : start + _UPSERT_BATCH]),
                Contract.deleted_at.is_(None),
            )
        )
        for row in rows:
            targets = sla_rules.Targets(row.response_target_hours, row.resolution_target_hours)
            found[row.vendor_id].append((row.id, targets))
    return found


def _clock(times: TicketTimes) -> sla_rules.TicketClock:
    """work_items' ticket times as the pure measure reads them (same fields)."""
    return sla_rules.TicketClock(
        id=times.id,
        type=times.type,
        created_at=times.created_at,
        first_responded_at=times.first_responded_at,
        resolved_at=times.resolved_at,
        ended_at=times.ended_at,
        ended_unresolved=times.ended_unresolved,
        response_sla_state=times.response_sla_state,
        resolution_sla_state=times.resolution_sla_state,
        response_breached=times.response_breached,
        resolution_breached=times.resolution_breached,
    )


def _tally_json(tally: sla_rules.Tally) -> dict[str, Any]:  # Any: the snapshot's JSON values
    share = tally.share
    return {
        "share": None if share is None else str(share),
        "met": {basis.value: tally.met[basis] for basis in sla_rules.Basis},
        "missed": {basis.value: tally.missed[basis] for basis in sla_rules.Basis},
        "open": {basis.value: tally.open[basis] for basis in sla_rules.Basis},
        "left_out": tally.left_out,
    }


def service_targets(
    contracts: Sequence[tuple[uuid.UUID, sla_rules.Targets]],
    times: Mapping[uuid.UUID, Sequence[TicketTimes]],
    window: Window,
    now: datetime,
) -> dict[str, Any]:  # Any: the snapshot's JSON values
    """Both measures over the tickets raised in `window` and linked to these contracts.

    A ticket under two of them counts once, against the stricter target (domain `tally`); only
    counts leave here, never a ticket.
    """
    linked = [
        (_clock(ticket), targets)
        for contract, targets in contracts
        for ticket in times.get(contract, ())
        if window.holds(ticket.created_at)
    ]
    tallies = sla_rules.tally(linked, now)
    return {measure.value: _tally_json(tallies[measure]) for measure in sla_rules.Measure}


async def contract_service_targets(
    session: AsyncSession, subject: Subject, contract_id: uuid.UUID, now: datetime
) -> dict[str, Any]:  # Any: the measures' JSON values
    """One contract's Service targets panel: its tickets raised in the last 90 days (plan §4).

    Worked out on read (one contract, so no snapshot), with contracts.view (404 otherwise). A
    ticket counts under each contract it is linked to here; the vendor's scorecard counts it once.
    Fails closed (vendor_scorecard_unavailable) without work_items' read, never a zero.
    """
    row = await get_contract(session, subject, contract_id)
    window = rules.period_window(
        ScorecardPeriod.LAST_90_DAYS, now.astimezone(await tenant_zone(session))
    )
    times = await ticket_times()(session, [row.id], since=window.start, until=now)
    targets = sla_rules.Targets(row.response_target_hours, row.resolution_target_hours)
    return service_targets([(row.id, targets)], times, window, now)


def _row(  # noqa: PLR0913 - one row's parts
    vendor: uuid.UUID,
    period: ScorecardPeriod,
    measures: Measures,
    currency: str,
    now: datetime,
    *,
    targets: dict[str, Any],  # Any: the snapshot's JSON values
) -> dict[str, Any]:  # Any: one row's column values of mixed types
    incidents = measures.incidents
    return {
        "id": new_id(),
        "vendor_id": vendor,
        "period": period.value,
        "computed_at": now,
        "on_time_pct": measures.on_time_pct,
        "lines_received": measures.lines_received,
        "on_time_count": measures.on_time_count,
        "orders_received": measures.orders_received,
        "sla_pct": measures.sla_pct,
        "incidents_total": None if incidents is None else incidents.total,
        "incidents_resolved": None if incidents is None else incidents.resolved,
        "incidents_with_sla": None if incidents is None else incidents.with_sla,
        "incidents_within_sla": None if incidents is None else incidents.within_sla,
        "spend": measures.spend,
        "spend_excluded": measures.spend_excluded,
        "currency": currency,
        "trend": measures.trend,
        "service_targets": targets,
    }


_OVERWRITTEN = (
    "computed_at",
    "on_time_pct",
    "lines_received",
    "on_time_count",
    "orders_received",
    "sla_pct",
    "incidents_total",
    "incidents_resolved",
    "incidents_with_sla",
    "incidents_within_sla",
    "spend",
    "spend_excluded",
    "currency",
    "trend",
    "service_targets",
)


async def _upsert(session: AsyncSession, rows: list[dict[str, Any]]) -> None:
    """One row per vendor and period: inserted, or overwritten in place (same ID)."""
    tenant = _tenant(session)
    for start in range(0, len(rows), _UPSERT_BATCH):
        statement = insert(VendorScorecard).values(
            [{**r, "tenant_id": tenant} for r in rows[start : start + _UPSERT_BATCH]]
        )
        await session.execute(
            statement.on_conflict_do_update(
                constraint="uq_vendor_scorecards_period",
                set_={
                    **{name: statement.excluded[name] for name in _OVERWRITTEN},
                    "updated_at": func.now(),
                },
            )
        )


def _span(windows: Iterable[Window]) -> Window:
    spans = list(windows)
    return Window(min(w.start for w in spans), max(w.end for w in spans))


async def compute_scorecards(
    session: AsyncSession, now: datetime, vendor_ids: Sequence[uuid.UUID] | None = None
) -> list[uuid.UUID]:
    """Recompute all three periods for every active vendor (or the given live ones).

    Overwrites the vendors' snapshots and writes one `vendor_scorecard.computed` event per
    vendor, in the caller's transaction. Returns the vendors computed. Running it twice changes
    nothing but `computed_at` (one row per vendor and period, always).
    """
    vendors = await _vendors(session, vendor_ids)
    if not vendors:
        return []
    zone = await tenant_zone(session)
    local_now = now.astimezone(zone)
    months = {p: rules.months(rules.period_window(p, local_now)) for p in PERIODS}
    windows = {m.window for found in months.values() for m in found}
    span = _span(windows)
    currency = await base_currency(session)
    deliveries = await _deliveries(session, vendors, span)
    invoices = await _invoices(session, vendors, span, currency)
    contracts = await _contract_items(session, vendors, span)
    assets = await vendor_assets()(session, vendors)
    # B8 (9014): the tickets linked to the vendors' contracts, raised in any period's span. Fails
    # closed (vendor_scorecard_unavailable) when work_items hasn't registered the read.
    periods = {p: rules.period_window(p, local_now) for p in PERIODS}
    linked = await _target_contracts(session, vendors)
    contract_ids = [c for found in linked.values() for c, _ in found]
    times: Mapping[uuid.UUID, Sequence[TicketTimes]] = {}
    if contract_ids:
        times = await ticket_times()(
            session, contract_ids, since=_span(periods.values()).start, until=now
        )
    # One port call (or a few, batched) per distinct month window, for every vendor at once.
    incidents: dict[Window, dict[uuid.UUID, Incidents | None]] = {}
    for window in sorted(windows, key=lambda w: (w.start, w.end)):
        incidents[window] = await _incidents(
            session, _groups(vendors, assets, contracts, window, zone), window
        )
    rows: list[dict[str, Any]] = []
    for vendor in vendors:
        for period in PERIODS:
            per_month: list[tuple[str, Tally]] = [
                (
                    month.key,
                    rules.tally_month(
                        month.window,
                        zone,
                        deliveries.get(vendor, ()),
                        invoices.get(vendor, ()),
                        incidents[month.window].get(vendor),
                    ),
                )
                for month in months[period]
            ]
            targets = service_targets(linked.get(vendor, []), times, periods[period], now)
            rows.append(
                _row(vendor, period, rules.measures(per_month), currency, now, targets=targets)
            )
    await _upsert(session, rows)
    for vendor in vendors:
        await record_event(
            session,
            VendorScorecardComputed(vendor_id=vendor, periods=[p.value for p in PERIODS]),
            aggregate_id=vendor,
        )
    return vendors


async def refresh_vendor(
    session: AsyncSession, subject: Subject, vendor_id: uuid.UUID, now: datetime
) -> None:
    """Recompute one vendor's scorecard now (vendors.manage); at most once a minute."""
    _require(subject, REFRESH)
    found = await session.scalar(
        select(Vendor.id).where(Vendor.id == vendor_id, Vendor.deleted_at.is_(None))
    )
    if found is None:
        raise NotFound(code="vendor_not_found")
    last = await session.scalar(
        select(func.min(VendorScorecard.computed_at)).where(VendorScorecard.vendor_id == vendor_id)
    )
    if last is not None and now - last < REFRESH_AFTER:
        seconds = int((REFRESH_AFTER - (now - last)).total_seconds()) + 1
        raise Conflict(code="vendor_scorecard_recent", params={"seconds": seconds})
    await compute_scorecards(session, now, [vendor_id])


# Paused for a read-only tenant (D-212: no writes); the next writable run catches up.
WHEN_READ_ONLY = Skip(PausedCategory.AUTOMATIONS)


async def due(session: AsyncSession, now: datetime) -> bool:
    """Whether the tenant's nightly run is due: an active vendor not computed since midnight."""
    zone = await tenant_zone(session)
    midnight = datetime.combine(now.astimezone(zone).date(), datetime.min.time(), zone)
    fresh = select(VendorScorecard.vendor_id).where(
        VendorScorecard.vendor_id == Vendor.id,
        VendorScorecard.period == ScorecardPeriod.THIS_YEAR.value,
        VendorScorecard.computed_at >= midnight,
    )
    stale = await session.scalar(
        select(Vendor.id)
        .where(Vendor.deleted_at.is_(None), Vendor.is_active, ~fresh.exists())
        .limit(1)
    )
    return stale is not None


async def scorecard_sweep(database: Database, settings: Settings) -> None:
    """Hourly in every tenant; recomputes once a day, after the tenant's own midnight."""
    del settings
    async for tenant in each_tenant(
        database, purpose="procurement__vendor_scorecards", when_read_only=WHEN_READ_ONLY
    ):
        async with database.tenant_session(TenantContext(tenant)) as session:
            now = datetime.now(UTC)
            if not await due(session, now):
                continue
            computed = await compute_scorecards(session, now)
        log.info("vendor_scorecards_computed", tenant_id=str(tenant), vendors=len(computed))


# --- reading ------------------------------------------------------------------------------------


def rows(subject: Subject, period: ScorecardPeriod, *, include_inactive: bool) -> Select[Any]:
    """The list's statement for `paginate`: live vendors, joined to one period's snapshot.

    The join (absent before the first run) lets a measure sort them; the snapshots themselves are
    read for the page with `snapshots_for`. Any: SQLAlchemy's row type of a one-entity SELECT.
    """
    _require(subject, VIEW)
    statement = (
        select(Vendor)
        .outerjoin(
            VendorScorecard,
            and_(VendorScorecard.vendor_id == Vendor.id, VendorScorecard.period == period.value),
        )
        .where(Vendor.deleted_at.is_(None))
    )
    if not include_inactive:
        statement = statement.where(Vendor.is_active)
    return statement


async def snapshots_for(
    session: AsyncSession, vendor_ids: Sequence[uuid.UUID], period: ScorecardPeriod
) -> dict[uuid.UUID, VendorScorecard]:
    """One page's snapshots of `period`, by vendor (the caller already checked vendors.view)."""
    if not vendor_ids:
        return {}
    found = await session.scalars(
        select(VendorScorecard).where(
            VendorScorecard.vendor_id.in_(set(vendor_ids)),
            VendorScorecard.period == period.value,
        )
    )
    return {row.vendor_id: row for row in found}


async def snapshots_of(
    session: AsyncSession, subject: Subject, vendor_id: uuid.UUID
) -> tuple[Vendor, dict[ScorecardPeriod, VendorScorecard]]:
    """One live vendor and its snapshots by period (a period missing before the first run)."""
    _require(subject, VIEW)
    vendor = await session.scalar(
        select(Vendor).where(Vendor.id == vendor_id, Vendor.deleted_at.is_(None))
    )
    if vendor is None:
        raise NotFound(code="vendor_not_found")
    found = await session.scalars(
        select(VendorScorecard).where(VendorScorecard.vendor_id == vendor_id)
    )
    return vendor, {ScorecardPeriod(row.period): row for row in found}


__all__ = [
    "REFRESH",
    "SCORECARD_FIELDS",
    "WHEN_READ_ONLY",
    "compute_scorecards",
    "due",
    "may_see_spend",
    "money_withheld",
    "refresh_vendor",
    "rows",
    "scorecard_sweep",
    "snapshots_for",
    "snapshots_of",
]
