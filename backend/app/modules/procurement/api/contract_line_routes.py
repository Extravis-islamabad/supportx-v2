"""A contract's line items, their entitlements and the work that uses them (WP-065 B6).

REQ-CON-018 and REQ-CON-009 (D-230). Every change is made under the CONTRACT's If-Match (a
line is a child of its contract, as a purchase order's lines are), and answers with the
contract's new ETag and the lines as they now stand.

- `GET  /procurement/contracts/{id}/lines`: the lines with their usage in the current period
  and the work linked to each (contracts.view; costs only with contracts.view_costs).
- `POST /procurement/contracts/{id}/lines`, `PUT .../lines/{line_id}`, `DELETE .../lines/{line_id}`
  (contracts.edit; a unit cost needs view_costs, refused rather than dropped).
- `POST .../lines/{line_id}/work` {work_item_id}: an incident handled under the line, which the
  person must be able to open; `DELETE .../lines/{line_id}/work/{use_id}` takes it off.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app.core.authorization import require_permission
from app.core.database import TenantSession
from app.core.errors import ProblemDetail
from app.modules.audit import audited
from app.modules.identity_access import Subject
from app.modules.procurement.domain import contract_lines as rules
from app.modules.procurement.domain.contract_lines import EntitlementUnit, LinePeriod
from app.modules.procurement.service import contract_lines as service
from app.modules.procurement.service import contracts as contracts_service
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.ratelimit import rate_limit
from app.shared.history import source_of

router = APIRouter(
    prefix="/procurement",
    tags=["procurement"],
    dependencies=[Depends(rate_limit("procurement"))],
    responses={
        401: {"model": ProblemDetail, "description": "Not signed in."},
        403: {"model": ProblemDetail, "description": "Missing permission or licence feature."},
    },
)
View = Annotated[Subject, Depends(require_permission(contracts_service.VIEW))]
Responses = dict[int | str, dict[str, object]]
WRITE: Responses = {
    404: {"model": ProblemDetail, "description": "contract_not_found, contract_line_not_found"},
    409: {"model": ProblemDetail, "description": "version_conflict, contract_closed"},
    422: {
        "model": ProblemDetail,
        "description": "required, out_of_range, too_long, too_many,"
        " contract_line_entitlement_without_unit, contract_line_call_outs_whole,"
        " contract_line_work_not_found, contract_line_work_linked, contract_line_work_full",
    },
}
_AUDIT = "contract.items_changed"


class ContractLineIn(BaseModel):
    """A line as sent (all of it). `unit_cost` only with contracts.view_costs (else 403)."""

    model_config = ConfigDict(extra="forbid")

    description: str = Field(min_length=1, max_length=rules.DESCRIPTION_MAX)
    quantity: int = Field(default=1, ge=1, le=1_000_000)
    unit_cost: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    period: LinePeriod = LinePeriod.TERM
    entitlement_unit: EntitlementUnit = EntitlementUnit.NONE
    entitlement: Decimal | None = Field(
        default=None,
        gt=0,
        max_digits=12,
        decimal_places=2,
        description="Hours or call-outs per period; required with a unit, absent without.",
    )
    alert_percent: int = Field(default=rules.ALERT_DEFAULT, ge=1, le=100)

    def as_input(self) -> service.LineInput:
        """The service's shape (whether a cost was sent decides the D-164 check)."""
        return service.LineInput(
            description=self.description,
            quantity=self.quantity,
            unit_cost=self.unit_cost,
            period=self.period,
            unit=self.entitlement_unit,
            entitlement=self.entitlement,
            alert_percent=self.alert_percent,
            cost_sent="unit_cost" in self.model_fields_set,
        )


class LineWorkIn(BaseModel):
    """An incident handled under the line."""

    model_config = ConfigDict(extra="forbid")

    work_item_id: uuid.UUID


class ContractLineWorkOut(BaseModel):
    """A linked work item; named only for a reader who may open it."""

    use_id: uuid.UUID
    work_item_id: uuid.UUID
    linked_at: datetime
    restricted: bool = Field(description="True: the reader may not open it (no name shown).")
    display_id: str | None
    subject: str | None


class ContractLineUsageOut(BaseModel):
    """The entitlement in the current period: hours to two places, call-outs whole."""

    period_start: date
    period_end: date | None = Field(description="Exclusive; null: open ended.")
    entitled: Decimal
    used: Decimal
    remaining: Decimal
    over: Decimal
    percent: int


class ContractLineOut(BaseModel):
    """A line, its usage now (null: no entitlement, or outside the term) and its work."""

    id: uuid.UUID
    position: int
    description: str
    quantity: int
    unit_cost: Decimal | None = Field(description="Null without contracts.view_costs (D-164).")
    line_total: Decimal | None = Field(description="Null without contracts.view_costs.")
    period: LinePeriod
    entitlement_unit: EntitlementUnit
    entitlement: Decimal | None
    alert_percent: int
    usage: ContractLineUsageOut | None
    work: list[ContractLineWorkOut]


class ContractLinesOut(BaseModel):
    """The contract's lines and, with contracts.view_costs, what they cost together."""

    lines: list[ContractLineOut]
    lines_total: Decimal | None = Field(description="Null without contracts.view_costs.")
    currency: str


def _line_out(view: service.LineView, *, cost: bool) -> ContractLineOut:
    line, usage, window = view.line, view.usage, view.window
    return ContractLineOut(
        id=line.id,
        position=line.position,
        description=line.description,
        quantity=line.quantity,
        unit_cost=line.unit_cost if cost else None,
        line_total=rules.line_total(line.quantity, line.unit_cost) if cost else None,
        period=LinePeriod(line.period),
        entitlement_unit=EntitlementUnit(line.entitlement_unit),
        entitlement=line.entitlement,
        alert_percent=line.alert_percent,
        usage=None
        if usage is None or window is None
        else ContractLineUsageOut(
            period_start=window.start,
            period_end=window.end,
            entitled=usage.entitled,
            used=usage.used,
            remaining=usage.remaining,
            over=usage.over,
            percent=usage.percent,
        ),
        work=[
            ContractLineWorkOut(
                use_id=w.use_id,
                work_item_id=w.work_item_id,
                linked_at=w.linked_at,
                restricted=w.display_id is None,
                display_id=w.display_id,
                subject=w.subject,
            )
            for w in view.work
        ],
    )


async def _listing(
    session: TenantSession, subject: Subject, contract_id: uuid.UUID
) -> ContractLinesOut:
    views = await service.lines_of(session, subject, contract_id)
    contract = await contracts_service.get_contract(session, subject, contract_id)
    cost = contracts_service.may_see_cost(subject)
    return ContractLinesOut(
        lines=[_line_out(v, cost=cost) for v in views],
        lines_total=service.lines_total([v.line for v in views]) if cost else None,
        currency=contract.currency,
    )


@router.get(
    "/contracts/{contract_id}/lines",
    summary="A contract's line items and their use",
    responses={404: {"model": ProblemDetail, "description": "contract_not_found"}},
)
async def list_lines(
    contract_id: uuid.UUID, session: TenantSession, subject: View, response: Response
) -> ContractLinesOut:
    """The lines in order, each with its usage in the current period and its linked work."""
    out = await _listing(session, subject, contract_id)
    contract = await contracts_service.get_contract(session, subject, contract_id)
    set_etag(response, contract.version)
    return out


@router.post(
    "/contracts/{contract_id}/lines",
    summary="Add a contract line",
    responses=WRITE,
    dependencies=[audited(_AUDIT, object_type="contract", object_param="contract_id")],
)
async def add_line(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    contract_id: uuid.UUID,
    body: ContractLineIn,
    session: TenantSession,
    subject: View,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> ContractLinesOut:
    """A new line at the end (contracts.edit; the contract's If-Match)."""
    row = await service.add_line(
        session,
        subject,
        contract_id,
        body.as_input(),
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, row.version)
    return await _listing(session, subject, contract_id)


@router.put(
    "/contracts/{contract_id}/lines/{line_id}",
    summary="Change a contract line",
    responses=WRITE,
    dependencies=[audited(_AUDIT, object_type="contract", object_param="contract_id")],
)
async def put_line(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    contract_id: uuid.UUID,
    line_id: uuid.UUID,
    body: ContractLineIn,
    session: TenantSession,
    subject: View,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> ContractLinesOut:
    """All of the line is sent; leave unit_cost out to keep it (as without view_costs)."""
    row = await service.update_line(
        session,
        subject,
        contract_id,
        line_id,
        body.as_input(),
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, row.version)
    return await _listing(session, subject, contract_id)


@router.delete(
    "/contracts/{contract_id}/lines/{line_id}",
    summary="Remove a contract line",
    responses=WRITE,
    dependencies=[audited(_AUDIT, object_type="contract", object_param="contract_id")],
)
async def delete_line(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    contract_id: uuid.UUID,
    line_id: uuid.UUID,
    session: TenantSession,
    subject: View,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> ContractLinesOut:
    """Remove a line (contracts.edit; the contract's If-Match)."""
    row = await service.remove_line(
        session, subject, contract_id, line_id, expected_version=version, source=source_of(request)
    )
    set_etag(response, row.version)
    return await _listing(session, subject, contract_id)


@router.post(
    "/contracts/{contract_id}/lines/{line_id}/work",
    summary="Link an incident handled under a contract line",
    responses=WRITE,
    dependencies=[audited(_AUDIT, object_type="contract", object_param="contract_id")],
)
async def link_work(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    contract_id: uuid.UUID,
    line_id: uuid.UUID,
    body: LineWorkIn,
    session: TenantSession,
    subject: View,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> ContractLinesOut:
    """One call-out, and its worklogs count as hours (an incident the person may open)."""
    row = await service.link_work(
        session,
        subject,
        contract_id,
        line_id,
        body.work_item_id,
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, row.version)
    return await _listing(session, subject, contract_id)


@router.delete(
    "/contracts/{contract_id}/lines/{line_id}/work/{use_id}",
    summary="Take linked work off a contract line",
    responses=WRITE,
    dependencies=[audited(_AUDIT, object_type="contract", object_param="contract_id")],
)
async def unlink_work(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    contract_id: uuid.UUID,
    line_id: uuid.UUID,
    use_id: uuid.UUID,
    session: TenantSession,
    subject: View,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> ContractLinesOut:
    """Linked by mistake (contracts.edit; the contract's If-Match)."""
    row = await service.unlink_work(
        session,
        subject,
        contract_id,
        line_id,
        use_id,
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, row.version)
    return await _listing(session, subject, contract_id)
