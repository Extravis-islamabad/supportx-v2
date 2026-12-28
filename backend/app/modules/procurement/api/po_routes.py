"""Purchase orders over HTTP under /api/v1/procurement (WP-065 B1). No business logic.

Reading needs `purchase_orders.view` (the trash `purchase_orders.delete`); every other check is
the service's. Money (unit costs, line totals, subtotal, tax, total) is absent without
`purchase_orders.view_costs` (D-164). Writes use If-Match; creates take an Idempotency-Key.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    SerializerFunctionWrapHandler,
    model_serializer,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.authorization import require_permission
from app.core.database import TenantSession
from app.core.errors import ProblemDetail
from app.core.tenancy import TenantContext
from app.modules.audit import audited
from app.modules.identity_access import Subject, get_policy
from app.modules.procurement.domain import purchase_orders as rules
from app.modules.procurement.domain import receiving
from app.modules.procurement.domain.purchase_orders import PoAction, PoLineKind, PoStatus
from app.modules.procurement.infra.models import PurchaseOrder, PurchaseOrderLine
from app.modules.procurement.service import po_approvals
from app.modules.procurement.service import purchase_orders as service
from app.modules.procurement.service.purchase_orders import PoView
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.listing import ListQuery, Page, list_query, paginate
from app.shared.api.ratelimit import rate_limit
from app.shared.history import source_of

Responses = dict[int | str, dict[str, object]]
WRITE: Responses = {
    404: {"model": ProblemDetail, "description": "purchase_order_not_found"},
    409: {
        "model": ProblemDetail,
        "description": "version_conflict, purchase_order_not_editable,"
        " purchase_order_action_not_allowed, purchase_order_action_refused or"
        " purchase_order_not_deletable.",
    },
}
LINE_WRITE: Responses = {
    **WRITE,
    404: {
        "model": ProblemDetail,
        "description": "purchase_order_not_found or purchase_order_line_not_found",
    },
}

router = APIRouter(
    prefix="/procurement",
    tags=["procurement"],
    dependencies=[Depends(rate_limit("procurement"))],
    responses={
        401: {"model": ProblemDetail, "description": "Not signed in."},
        403: {"model": ProblemDetail, "description": "Missing permission or licence feature."},
    },
)

View = Annotated[Subject, Depends(require_permission(service.VIEW))]


async def _money_withheld(request: Request, tenant: TenantContext) -> frozenset[str]:
    """Never filter or sort on the total without purchase_orders.view_costs (D-164)."""
    return service.money_withheld(await get_policy(request).subject_for(request, tenant))


OrdersQuery = Annotated[
    ListQuery,
    Depends(
        list_query(
            service.PO_FIELDS,
            extra_parameters=frozenset({"view"}),
            exclude_for=_money_withheld,
        )
    ),
]

_MONEY_NOTE = "Absent without purchase_orders.view_costs (D-164)."


class _Withholding(BaseModel):
    """Leaves the money fields out entirely for a reader without the right: absent, never 0."""

    _withheld: frozenset[str] = PrivateAttr(default=frozenset())

    # Unannotated on purpose: with a return annotation Pydantic takes the response schema from it
    # (a bare object, every field lost from OpenAPI and the typed client); without one it keeps
    # the model's own schema.
    @model_serializer(mode="wrap")
    def _without_withheld(self, handler: SerializerFunctionWrapHandler):  # type: ignore[no-untyped-def]  # noqa: ANN202 - see above
        data: dict[str, Any] = handler(self)
        for name in self._withheld:
            data.pop(name, None)
        return data

    def withholding(self, names: frozenset[str]) -> None:
        """Set once when built."""
        self._withheld = names


class PoActionStateOut(BaseModel):
    """One action as the screen shows it."""

    action: PoAction
    allowed: bool
    reason: str | None = Field(description="Why not (a code the UI labels), when not allowed.")


class PoRefNameOut(BaseModel):
    """How a referenced person, vendor, contract or site reads (never its ID)."""

    label: str | None
    restricted: bool
    gone: bool


LINE_MONEY = frozenset({"unit_cost", "line_total"})
ORDER_MONEY = frozenset({"subtotal", "tax_amount", "total"})


class PoLineOut(_Withholding):
    """One line of an order."""

    id: uuid.UUID
    position: int
    kind: PoLineKind
    item_text: str
    product_id: uuid.UUID | None
    quantity: int
    received_quantity: int
    unit_cost: Decimal | None = Field(default=None, description=_MONEY_NOTE + " null: not set.")
    line_total: Decimal | None = Field(default=None, description=_MONEY_NOTE)
    makes_records: bool = Field(
        description="Receiving makes assets, stock or licences (a catalogue product); false: "
        "counted only, or refused for a software line without its title (VMQA-62: the form "
        "and the receive dialog say so first)."
    )

    @classmethod
    def of(cls, line: PurchaseOrderLine, *, cost: bool) -> "PoLineOut":
        """From the row; `cost`: the reader holds purchase_orders.view_costs."""
        total = rules.line_total(rules.Line(line.quantity, line.unit_cost))
        out = cls(
            id=line.id,
            position=line.position,
            kind=PoLineKind(line.kind),
            item_text=line.item_text,
            product_id=line.product_id,
            quantity=line.quantity,
            received_quantity=line.received_quantity,
            unit_cost=line.unit_cost if cost else None,
            line_total=total if cost else None,
            makes_records=receiving.makes_records(PoLineKind(line.kind), line.product_id),
        )
        out.withholding(frozenset() if cost else LINE_MONEY)
        return out


class PurchaseOrderOut(_Withholding):
    """A purchase order (PUR-005)."""

    id: uuid.UUID
    display_id: str
    title: str
    status: PoStatus
    vendor_id: uuid.UUID | None = Field(
        description="Empty only on a draft a low stock made (BID-029), until a vendor is chosen; "
        "it can't leave draft without one."
    )
    contract_id: uuid.UUID | None
    requester_id: uuid.UUID
    cost_centre: str | None = Field(description="The cost centre's code (kept beside its ID).")
    cost_centre_id: uuid.UUID | None = Field(
        description="Organization's cost centre (D-231); empty on an older order whose text "
        "named no centre."
    )
    deliver_site_id: uuid.UUID | None
    deliver_note: str | None
    needed_by: date | None
    currency: str = Field(description="The order's currency: the tenant's (one until currencies).")
    tax_rate: Decimal | None = Field(description="Sales tax in percent; null: none.")
    subtotal: Decimal | None = Field(default=None, description=_MONEY_NOTE)
    tax_amount: Decimal | None = Field(default=None, description=_MONEY_NOTE)
    total: Decimal | None = Field(default=None, description=_MONEY_NOTE)
    notes: str | None
    status_changed_at: datetime | None
    created_at: datetime
    created_by: uuid.UUID | None
    updated_at: datetime
    deleted_at: datetime | None
    version: int
    lines: list[PoLineOut] = Field(
        default_factory=list, description="On a single read only: the lines in their order."
    )
    line_count: int | None = Field(default=None, description="On a single read only.")
    actions: list[PoActionStateOut] = Field(
        default_factory=list, description="On a single read only: every action, allowed or not."
    )
    names: dict[str, PoRefNameOut] = Field(
        default_factory=dict,
        description="The requester, vendor, contract and site by ID, as you may see them.",
    )

    @classmethod
    def of(
        cls,
        row: PurchaseOrder,
        *,
        cost: bool,
        names: dict[str, service.RefName] | None = None,
        lines: list[PurchaseOrderLine] | None = None,
        actions: list[service.ActionState] | None = None,
    ) -> "PurchaseOrderOut":
        """From the row (and, on a single read, its lines and action states)."""
        out = cls(
            id=row.id,
            display_id=row.display_id,
            title=row.title,
            status=PoStatus(row.status),
            vendor_id=row.vendor_id,
            contract_id=row.contract_id,
            requester_id=row.requester_id,
            cost_centre=row.cost_centre,
            cost_centre_id=row.cost_centre_id,
            deliver_site_id=row.deliver_site_id,
            deliver_note=row.deliver_note,
            needed_by=row.needed_by,
            currency=row.currency,
            tax_rate=row.tax_rate,
            subtotal=row.subtotal if cost else None,
            tax_amount=row.tax_amount if cost else None,
            total=row.total if cost else None,
            notes=row.notes,
            status_changed_at=row.status_changed_at,
            created_at=row.created_at,
            created_by=row.created_by,
            updated_at=row.updated_at,
            deleted_at=row.deleted_at,
            version=row.version,
            lines=[PoLineOut.of(ln, cost=cost) for ln in lines or []],
            line_count=None if lines is None else len(lines),
            actions=[
                PoActionStateOut(action=PoAction(a.action), allowed=a.allowed, reason=a.reason)
                for a in actions or []
            ],
            names={
                key: PoRefNameOut(label=n.label, restricted=n.restricted, gone=n.gone)
                for key, n in (names or {}).items()
            },
        )
        out.withholding(frozenset() if cost else ORDER_MONEY)
        return out


class PoLineIn(BaseModel):
    """A new line. A unit cost needs purchase_orders.view_costs; submitting needs every one."""

    model_config = ConfigDict(extra="forbid")

    kind: PoLineKind
    item_text: str = Field(min_length=1, max_length=rules.ITEM_TEXT_MAX)
    product_id: uuid.UUID | None = None
    quantity: int = Field(ge=1, le=rules.QUANTITY_MAX)
    unit_cost: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)


class PoLinePatch(BaseModel):
    """Line fields to change (only those sent)."""

    model_config = ConfigDict(extra="forbid")

    kind: PoLineKind | None = None
    item_text: str | None = Field(default=None, min_length=1, max_length=rules.ITEM_TEXT_MAX)
    product_id: uuid.UUID | None = None
    quantity: int | None = Field(default=None, ge=1, le=rules.QUANTITY_MAX)
    unit_cost: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)


class PurchaseOrderIn(BaseModel):
    """A new order (a draft). The requester is you unless named."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=rules.TITLE_MAX)
    vendor_id: uuid.UUID
    contract_id: uuid.UUID | None = None
    requester_id: uuid.UUID | None = None
    cost_centre: str | None = Field(
        default=None,
        max_length=rules.COST_CENTRE_MAX,
        description="A cost centre's code or English name (older clients); an unknown one is "
        "refused. cost_centre_id wins when both are sent.",
    )
    cost_centre_id: uuid.UUID | None = None  # WP-065 B7 (D-231): the picker
    deliver_site_id: uuid.UUID | None = None
    deliver_note: str | None = Field(default=None, max_length=rules.DELIVER_NOTE_MAX)
    needed_by: date | None = None
    tax_rate: Decimal | None = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)
    notes: str | None = Field(default=None, max_length=rules.TEXT_MAX)
    lines: list[PoLineIn] = Field(default_factory=list, max_length=rules.LINES_MAX)


class PurchaseOrderPatch(BaseModel):
    """A draft's fields to change (only those sent; null clears an optional one)."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=rules.TITLE_MAX)
    vendor_id: uuid.UUID | None = None
    contract_id: uuid.UUID | None = None
    requester_id: uuid.UUID | None = None
    cost_centre: str | None = Field(
        default=None,
        max_length=rules.COST_CENTRE_MAX,
        description="A cost centre's code or English name (older clients); an unknown one is "
        "refused. cost_centre_id wins when both are sent.",
    )
    cost_centre_id: uuid.UUID | None = None  # WP-065 B7 (D-231): the picker
    deliver_site_id: uuid.UUID | None = None
    deliver_note: str | None = Field(default=None, max_length=rules.DELIVER_NOTE_MAX)
    needed_by: date | None = None
    tax_rate: Decimal | None = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)
    notes: str | None = Field(default=None, max_length=rules.TEXT_MAX)


class PoActionIn(BaseModel):
    """An action on an order; a reason for cancel (required), close or withdraw."""

    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=rules.REASON_MAX)


# Required fields a PATCH may not clear (null means "leave it", not "clear it").
_REQUIRED = {"title", "vendor_id", "requester_id"}
_LINE_REQUIRED = {"kind", "item_text", "quantity"}


async def _out(session: AsyncSession, subject: Subject, row: PurchaseOrder) -> PurchaseOrderOut:
    """One order as a single read shows it: lines, action states and its references' names."""
    return PurchaseOrderOut.of(
        row,
        cost=service.may_see_cost(subject),
        names=await service.names_for(session, subject, [row]),
        lines=await service.lines_of(session, row.id),
        actions=await service.action_states(session, subject, row),
    )


def _sent(body: BaseModel, required: set[str]) -> dict[str, Any]:
    sent = body.model_dump(include=body.model_fields_set)
    return {k: v for k, v in sent.items() if v is not None or k not in required}


@router.get("/purchase-orders", summary="Purchase orders")
async def list_purchase_orders(
    session: TenantSession,
    query: OrdersQuery,
    subject: View,
    view: Annotated[PoView, Query(description="A built-in view.")] = PoView.ALL,
) -> Page[PurchaseOrderOut]:
    """Orders of one view, filtered (the DSL) and paged."""
    page = await paginate(session, service.rows(subject, view), query)
    names = await service.names_for(session, subject, page.rows)
    cost = service.may_see_cost(subject)
    return Page[PurchaseOrderOut](
        items=[PurchaseOrderOut.of(row, cost=cost, names=names) for row in page.rows],
        next_cursor=page.next_cursor,
        has_more=page.has_more,
        estimated_total=page.estimated_total,
    )


@router.post(
    "/purchase-orders",
    summary="Raise a purchase order",
    status_code=status.HTTP_201_CREATED,
    response_model=PurchaseOrderOut,
    dependencies=[audited("purchase_order.created", object_type="purchase_order")],
)
async def create_purchase_order(
    body: PurchaseOrderIn,
    session: TenantSession,
    subject: View,
    idempotency: Idempotency,
    request: Request,
) -> Response:
    """A new draft order (purchase_orders.create). Send an Idempotency-Key."""

    async def run() -> Created:
        values = body.model_dump(exclude_none=True, exclude={"lines"})
        lines = [ln.model_dump(include=ln.model_fields_set) for ln in body.lines]
        row = await service.create_order(
            session, subject, values, lines=lines, source=source_of(request)
        )
        out = await _out(session, subject, row)
        return Created(body=out, headers={"ETag": f'"{row.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.get(
    "/purchase-orders/{order_id}",
    summary="Get a purchase order",
    responses={404: {"model": ProblemDetail, "description": "purchase_order_not_found"}},
)
async def get_purchase_order(
    order_id: uuid.UUID,
    session: TenantSession,
    subject: View,
    response: Response,
    trashed: Annotated[bool, Query(description="One in the trash.")] = False,  # noqa: FBT002 - a query flag (FastAPI)
) -> PurchaseOrderOut:
    """One order with its lines and every action's state."""
    row = await service.get_order(session, subject, order_id, trashed=trashed)
    set_etag(response, row.version)
    return await _out(session, subject, row)


@router.patch(
    "/purchase-orders/{order_id}",
    summary="Change a purchase order",
    responses=WRITE,
    dependencies=[
        audited("purchase_order.updated", object_type="purchase_order", object_param="order_id")
    ],
)
async def patch_purchase_order(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    order_id: uuid.UUID,
    body: PurchaseOrderPatch,
    session: TenantSession,
    subject: View,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> PurchaseOrderOut:
    """Change a draft's fields sent (purchase_orders.edit; If-Match)."""
    row = await service.update_order(
        session,
        subject,
        order_id,
        _sent(body, _REQUIRED),
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, row.version)
    return await _out(session, subject, row)


@router.delete(
    "/purchase-orders/{order_id}",
    summary="Move a purchase order to the trash",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=WRITE,
    dependencies=[
        audited("purchase_order.deleted", object_type="purchase_order", object_param="order_id")
    ],
)
async def delete_purchase_order(
    order_id: uuid.UUID,
    session: TenantSession,
    subject: View,
    version: ExpectedVersion,
    request: Request,
) -> None:
    """A draft or canceled order to the trash (purchase_orders.delete)."""
    await service.delete_order(
        session, subject, order_id, expected_version=version, source=source_of(request)
    )


@router.post(
    "/purchase-orders/{order_id}/restore",
    summary="Restore a purchase order from the trash",
    responses=WRITE,
    dependencies=[
        audited("purchase_order.restored", object_type="purchase_order", object_param="order_id")
    ],
)
async def restore_purchase_order(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    order_id: uuid.UUID,
    session: TenantSession,
    subject: View,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> PurchaseOrderOut:
    """Back from the trash (purchase_orders.delete)."""
    row = await service.restore_order(
        session, subject, order_id, expected_version=version, source=source_of(request)
    )
    set_etag(response, row.version)
    return await _out(session, subject, row)


@router.post(
    "/purchase-orders/{order_id}/lines",
    summary="Add a line to a purchase order",
    responses=WRITE,
    dependencies=[
        audited(
            "purchase_order.lines_changed", object_type="purchase_order", object_param="order_id"
        )
    ],
)
async def add_purchase_order_line(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    order_id: uuid.UUID,
    body: PoLineIn,
    session: TenantSession,
    subject: View,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> PurchaseOrderOut:
    """A line on a draft (purchase_orders.edit; the order's If-Match)."""
    row = await service.add_line(
        session,
        subject,
        order_id,
        body.model_dump(include=body.model_fields_set),
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, row.version)
    return await _out(session, subject, row)


@router.patch(
    "/purchase-orders/{order_id}/lines/{line_id}",
    summary="Change a purchase order line",
    responses=LINE_WRITE,
    dependencies=[
        audited(
            "purchase_order.lines_changed", object_type="purchase_order", object_param="order_id"
        )
    ],
)
async def patch_purchase_order_line(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    order_id: uuid.UUID,
    line_id: uuid.UUID,
    body: PoLinePatch,
    session: TenantSession,
    subject: View,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> PurchaseOrderOut:
    """Change a draft's line (purchase_orders.edit; the order's If-Match)."""
    row = await service.update_line(
        session,
        subject,
        order_id,
        line_id,
        _sent(body, _LINE_REQUIRED),
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, row.version)
    return await _out(session, subject, row)


@router.delete(
    "/purchase-orders/{order_id}/lines/{line_id}",
    summary="Remove a purchase order line",
    responses=LINE_WRITE,
    dependencies=[
        audited(
            "purchase_order.lines_changed", object_type="purchase_order", object_param="order_id"
        )
    ],
)
async def delete_purchase_order_line(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    order_id: uuid.UUID,
    line_id: uuid.UUID,
    session: TenantSession,
    subject: View,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> PurchaseOrderOut:
    """Take a line off a draft (purchase_orders.edit; the order's If-Match)."""
    row = await service.remove_line(
        session, subject, order_id, line_id, expected_version=version, source=source_of(request)
    )
    set_etag(response, row.version)
    return await _out(session, subject, row)


# Last: `/{action}` would otherwise catch `/restore` and `/lines` (routes match in order).
@router.post(
    "/purchase-orders/{order_id}/{action}",
    summary="Submit, withdraw, mark ordered, close or cancel a purchase order",
    responses=WRITE,
    dependencies=[
        audited(
            "purchase_order.status_changed", object_type="purchase_order", object_param="order_id"
        )
    ],
)
async def act_on_purchase_order(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    order_id: uuid.UUID,
    action: PoAction,
    body: PoActionIn,
    session: TenantSession,
    subject: View,
    version: ExpectedVersion,
    response: Response,
    request: Request,
) -> PurchaseOrderOut:
    """`cancel` needs purchase_orders.cancel and a reason; the rest purchase_orders.edit."""
    row = await service.act(
        session,
        subject,
        order_id,
        action,
        reason=body.reason,
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, row.version)
    return await _out(session, subject, row)


# --- the order's approval (B2-UI) ---------------------------------------------------------------


class OrderApproverOut(BaseModel):
    """One person on a stage. `person_id` keys `names`; null: the approval administrators."""

    person_id: uuid.UUID | None
    on_behalf_of_id: uuid.UUID | None = Field(
        description="Set when a delegate holds the row for this person (`person_id` decides)."
    )
    state: str = Field(description="pending, approved, rejected, closed, or waiting (planned).")
    decided_at: datetime | None


class OrderApprovalStageOut(BaseModel):
    """A stage of the latest round, in order."""

    number: int
    rule: str = Field(description="any, all or majority.")
    state: str = Field(description="done, current, waiting, approved or rejected.")
    approvers: list[OrderApproverOut]


class OrderApprovalMineOut(BaseModel):
    """The viewer's own row, only when the engine would accept their decision now.

    Send it to POST /api/v1/approvals/{approval_id}/decision with If-Match: "{version}".
    """

    approval_id: uuid.UUID
    version: int
    comments_required: bool
    on_behalf_of_id: uuid.UUID | None


class OrderApprovalOut(BaseModel):
    """An order's latest approval round. `round` 0: never sent into stages (no stages, no mine)."""

    round: int
    stages: list[OrderApprovalStageOut]
    mine: OrderApprovalMineOut | None
    names: dict[str, str] = Field(
        description="Display names by person ID (rule d); a withheld one is absent."
    )


@router.get(
    "/purchase-orders/{order_id}/approval",
    summary="A purchase order's approval round",
    responses={404: {"model": ProblemDetail, "description": "purchase_order_not_found"}},
)
async def order_approval(
    order_id: uuid.UUID, session: TenantSession, subject: View
) -> OrderApprovalOut:
    """Its stages, who approves each and where they stand, and the viewer's own row (B2-UI).

    purchase_orders.view, as the order itself. No comments and no amounts. `mine` is set only for
    an approver (or their active delegate) the engine would let decide now: never the order's own
    side (D-223), so the buyer sees the stages and no Approve.
    """
    row = await service.get_order(session, subject, order_id)
    found = await po_approvals.approval_of(session, subject, row)
    return OrderApprovalOut(
        round=found.round,
        stages=[
            OrderApprovalStageOut(
                number=s.number,
                rule=s.rule,
                state=s.state,
                approvers=[
                    OrderApproverOut(
                        person_id=a.person_id,
                        on_behalf_of_id=a.on_behalf_of_id,
                        state=a.state,
                        decided_at=a.decided_at,
                    )
                    for a in s.approvers
                ],
            )
            for s in found.stages
        ],
        mine=None
        if found.mine is None
        else OrderApprovalMineOut(
            approval_id=found.mine.approval_id,
            version=found.mine.version,
            comments_required=found.mine.comments_required,
            on_behalf_of_id=found.mine.on_behalf_of_id,
        ),
        names=dict(found.names),
    )
