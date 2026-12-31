"""Vendor scorecards over HTTP under /api/v1/procurement (WP-065 B8, D-229). No business logic.

Reading needs `vendors.view`; spend is money, so without `purchase_orders.view_costs` it is null
and `spend_hidden` is true, and the list may not be sorted or filtered on it (D-164). Recomputing
one vendor now needs `vendors.manage`, is audited, and runs at most once a minute per vendor.
"""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from app.core.authorization import require_permission
from app.core.database import TenantSession
from app.core.errors import ProblemDetail
from app.core.tenancy import TenantContext
from app.modules.audit import audited
from app.modules.identity_access import Subject, get_policy
from app.modules.procurement.domain import scorecards as rules
from app.modules.procurement.domain.scorecards import PERIODS, ScorecardPeriod, ScorecardTone
from app.modules.procurement.infra.models import Vendor, VendorScorecard
from app.modules.procurement.service import scorecards as service
from app.modules.procurement.service.vendors import VIEW
from app.shared.api.listing import ListQuery, Page, list_query, paginate
from app.shared.api.ratelimit import rate_limit

router = APIRouter(
    prefix="/procurement",
    tags=["procurement"],
    dependencies=[Depends(rate_limit("procurement"))],
    responses={
        401: {"model": ProblemDetail, "description": "Not signed in."},
        403: {"model": ProblemDetail, "description": "Missing permission or licence feature."},
    },
)

View = Annotated[Subject, Depends(require_permission(VIEW))]
Refresh = Annotated[Subject, Depends(require_permission(service.REFRESH))]


async def _money_withheld(request: Request, tenant: TenantContext) -> frozenset[str]:
    """Never sort or filter on spend without purchase_orders.view_costs (D-164)."""
    return service.money_withheld(await get_policy(request).subject_for(request, tenant))


ScorecardsQuery = Annotated[
    ListQuery,
    Depends(
        list_query(
            service.SCORECARD_FIELDS,
            extra_parameters=frozenset({"period", "include_inactive"}),
            exclude_for=_money_withheld,
        )
    ),
]

_SPEND_NOTE = "Null without purchase_orders.view_costs (D-164); see spend_hidden."


class TrendPointOut(BaseModel):
    """One month of the period (the first and last clipped to it)."""

    month: str = Field(description="YYYY-MM, in the tenant's calendar.")
    on_time_pct: float | None = Field(description="Null: no line counted that month.")
    spend: Decimal | None = Field(description=_SPEND_NOTE)
    incidents: int | None = Field(description="Null: not counted (too many covered items).")


class BasisCountsOut(BaseModel):
    """One outcome's tickets, by what they were measured against."""

    contract: int = Field(description="Against the contract's target, in calendar hours.")
    policy: int = Field(description="Against the ticket's SLA policy (no contract target).")


class ServiceTargetOut(BaseModel):
    """One measure (response or resolution) against contract targets or SLA policy (B8)."""

    pct: float | None = Field(
        description="Met, of those met or missed; null: no ticket measured (never 0 or 100)."
    )
    tone: ScorecardTone | None
    met: BasisCountsOut
    missed: BasisCountsOut
    open: BasisCountsOut = Field(description="Still within the target: not counted yet.")
    left_out: int = Field(
        description="Neither a contract target nor an SLA outcome, or ended within its target."
    )


class ServiceTargetsOut(BaseModel):
    """The tickets linked to the vendor's contracts, raised in the period (B8, D-229)."""

    response: ServiceTargetOut
    resolution: ServiceTargetOut


def _target(stored: dict[str, Any]) -> ServiceTargetOut:  # Any: stored JSON
    share = stored.get("share")
    pct = None if share is None else Decimal(str(share))

    def counts(key: str) -> BasisCountsOut:
        found = stored.get(key) or {}
        return BasisCountsOut(
            contract=int(found.get("contract", 0)), policy=int(found.get("policy", 0))
        )

    return ServiceTargetOut(
        pct=None if pct is None else float(pct),
        tone=rules.tone(pct),
        met=counts("met"),
        missed=counts("missed"),
        open=counts("open"),
        left_out=int(stored.get("left_out", 0)),
    )


def targets_of(found: dict[str, Any]) -> ServiceTargetsOut:  # Any: the measures' JSON
    """Both measures, as service.scorecards.service_targets works them out."""
    return ServiceTargetsOut(
        response=_target(found["response"]), resolution=_target(found["resolution"])
    )


def targets_out(stored: dict[str, Any]) -> ServiceTargetsOut | None:  # Any: stored JSON
    """A snapshot's measures; None when it was computed before 9014 (the next run fills it)."""
    if "response" not in stored or "resolution" not in stored:
        return None
    return targets_of(stored)


class VendorScorecardOut(BaseModel):
    """A vendor's measures over one period, as last computed."""

    vendor_id: uuid.UUID
    period: ScorecardPeriod
    computed_at: datetime
    on_time_pct: float | None = Field(description="Null: no data (no line with a needed-by).")
    on_time_tone: ScorecardTone | None
    lines_received: int = Field(description="Receipt lines counted (orders with a needed-by).")
    on_time_count: int
    orders_received: int
    sla_pct: float | None = Field(description="Null: no data (no incident with an SLA outcome).")
    sla_tone: ScorecardTone | None
    incidents_total: int | None = Field(description="Null: not counted (too many items).")
    incidents_resolved: int | None
    incidents_with_sla: int | None
    incidents_within_sla: int | None
    spend: Decimal | None = Field(description=_SPEND_NOTE)
    currency: str | None = Field(description="The tenant's base currency; null with spend.")
    spend_excluded: int | None = Field(
        description="Invoices left out of spend: their order is not in the base currency"
        " (D-253, never converted). " + _SPEND_NOTE
    )
    spend_hidden: bool
    trend: list[TrendPointOut]
    service_targets: ServiceTargetsOut | None = Field(
        default=None, description="Null: not computed with them yet (the next run fills it)."
    )

    @classmethod
    def of(cls, row: VendorScorecard, *, spend: bool) -> "VendorScorecardOut":
        """From the snapshot; money only for the cost right."""
        on_time = None if row.on_time_pct is None else float(row.on_time_pct)
        sla = None if row.sla_pct is None else float(row.sla_pct)
        return cls(
            vendor_id=row.vendor_id,
            period=ScorecardPeriod(row.period),
            computed_at=row.computed_at,
            on_time_pct=on_time,
            on_time_tone=rules.tone(row.on_time_pct),
            lines_received=row.lines_received,
            on_time_count=row.on_time_count,
            orders_received=row.orders_received,
            sla_pct=sla,
            sla_tone=rules.tone(row.sla_pct),
            incidents_total=row.incidents_total,
            incidents_resolved=row.incidents_resolved,
            incidents_with_sla=row.incidents_with_sla,
            incidents_within_sla=row.incidents_within_sla,
            spend=row.spend if spend else None,
            currency=row.currency if spend else None,
            spend_excluded=row.spend_excluded if spend else None,
            spend_hidden=not spend,
            trend=[_point(p, spend=spend) for p in row.trend],
            service_targets=targets_out(row.service_targets or {}),
        )


def _point(point: dict[str, Any], *, spend: bool) -> TrendPointOut:  # Any: stored JSON
    pct = point.get("on_time_pct")
    money = point.get("spend")
    return TrendPointOut(
        month=str(point["month"]),
        on_time_pct=None if pct is None else float(pct),
        spend=Decimal(str(money)) if spend and money is not None else None,
        incidents=point.get("incidents"),
    )


class VendorScorecardRowOut(BaseModel):
    """One vendor on the scorecards list, with its snapshot of the chosen period."""

    vendor_id: uuid.UUID
    vendor_name: str
    is_active: bool
    scorecard: VendorScorecardOut | None = Field(description="Null before the first run.")


class VendorScorecardsOut(BaseModel):
    """One vendor's three periods (its Scorecard tab)."""

    vendor_id: uuid.UUID
    periods: list[VendorScorecardOut] = Field(
        description="last_90_days, this_year, last_year, as computed; empty before the first run."
    )
    may_refresh: bool = Field(description="Whether the reader may recompute it now.")


@router.get("/vendor-scorecards", summary="Vendor scorecards")
async def list_scorecards(
    session: TenantSession,
    query: ScorecardsQuery,
    subject: View,
    period: Annotated[ScorecardPeriod, Query()] = ScorecardPeriod.THIS_YEAR,
    include_inactive: Annotated[bool, Query()] = False,  # noqa: FBT002 - a query flag (FastAPI)
) -> Page[VendorScorecardRowOut]:
    """Vendors with their measures over one period, by name unless sorted by a measure."""
    page = await paginate(
        session, service.rows(subject, period, include_inactive=include_inactive), query
    )
    vendors: list[Vendor] = page.rows
    found = await service.snapshots_for(session, [v.id for v in vendors], period)
    spend = service.may_see_spend(subject)
    return Page[VendorScorecardRowOut](
        items=[
            VendorScorecardRowOut(
                vendor_id=v.id,
                vendor_name=v.name,
                is_active=v.is_active,
                scorecard=None
                if v.id not in found
                else VendorScorecardOut.of(found[v.id], spend=spend),
            )
            for v in vendors
        ],
        next_cursor=page.next_cursor,
        has_more=page.has_more,
        estimated_total=page.estimated_total,
    )


async def _out(
    session: TenantSession, subject: Subject, vendor_id: uuid.UUID
) -> VendorScorecardsOut:
    _, found = await service.snapshots_of(session, subject, vendor_id)
    spend = service.may_see_spend(subject)
    return VendorScorecardsOut(
        vendor_id=vendor_id,
        periods=[VendorScorecardOut.of(found[p], spend=spend) for p in PERIODS if p in found],
        may_refresh=subject.holds(service.REFRESH),
    )


@router.get(
    "/vendors/{vendor_id}/scorecard",
    summary="A vendor's scorecard",
    responses={404: {"model": ProblemDetail, "description": "vendor_not_found"}},
)
async def get_scorecard(
    vendor_id: uuid.UUID, session: TenantSession, subject: View
) -> VendorScorecardsOut:
    """The vendor's measures over each period, with their monthly trend."""
    return await _out(session, subject, vendor_id)


@router.post(
    "/vendors/{vendor_id}/scorecard/refresh",
    summary="Recompute a vendor's scorecard",
    responses={
        404: {"model": ProblemDetail, "description": "vendor_not_found"},
        409: {
            "model": ProblemDetail,
            "description": "vendor_scorecard_recent (computed under a minute ago), or"
            " vendor_scorecard_unavailable.",
        },
    },
    dependencies=[
        audited("vendor.scorecard_refreshed", object_type="vendor", object_param="vendor_id")
    ],
)
async def refresh_scorecard(
    vendor_id: uuid.UUID, session: TenantSession, subject: Refresh
) -> VendorScorecardsOut:
    """Work the scorecard out again now (vendors.manage). Safe to retry: it only recomputes."""
    await service.refresh_vendor(session, subject, vendor_id, datetime.now(UTC))
    return await _out(session, subject, vendor_id)
