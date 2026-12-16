"""Orders of several catalogue items (WP-047b S4b-1; REQ-SR-013, REQ-CAT-023).

An order is one submission: a cart's lines, or a bundle's chosen items. Each line is raised as
a single request would be (`request_raise.raise_record`: audience, answers, quantity and limits,
approvals, SLA, the D-184 estimate), all in **one transaction**, so a bad line leaves nothing
behind. The order has no approvals, SLA or fulfilment of its own: its status follows its
requests (the close consumer, `on_child_status`), and reading it shows only the requests the
reader may see, with "n more you can't see" for the rest, never their names or prices.
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, FieldError, NotFound, ValidationFailed
from app.modules.identity_access import Subject
from app.modules.work_items.domain import orders as rules
from app.modules.work_items.domain.lifecycle import StatusCategory
from app.modules.work_items.domain.types import SERVICE_REQUEST
from app.modules.work_items.events import OrderChanged, OrderSubmitted
from app.modules.work_items.infra.models import ServiceRequestOrder, WorkItem
from app.modules.work_items.service import portal_access, request_raise
from app.modules.work_items.service import work_items as items
from app.modules.work_items.service.realtime import ORDER_KIND
from app.shared.db.display_ids import next_display_id
from app.shared.events import ConsumerSpec, EventEnvelope, record_event
from app.shared.history import Source
from app.shared.ids import new_id
from app.shared.realtime import ChannelAccess, ChannelRequest, ChannelSpec
from app.shared.tenants import Keep

ORDER_PREFIX = "ORD"
ORDER_NOT_FOUND = "order_not_found"


@dataclass(frozen=True)
class OrderLine:
    """One line: an item, its answers and quantity (as a single request takes them)."""

    catalog_item_id: uuid.UUID
    answers: Mapping[str, Any]
    quantity: int | None = None
    # As a single request takes it: the item's subject template fills it when absent, else it is
    # required (the portal's form sends the item's name, as it does for one request).
    subject: str | None = None


@dataclass(frozen=True)
class OrderView:
    """An order as one reader may see it: its requests they may see, and how many they may not."""

    order: ServiceRequestOrder
    requests: tuple[WorkItem, ...]
    # How many of its requests this reader may not see; None when they may not know even that
    # (only the order's requester or submitter, or a reader of every request, is told).
    hidden: int | None
    progress: Mapping[rules.OrderPart, int]


def _line_error(index: int, error: AppError) -> AppError:
    """The line's own error, its fields under `lines.<index>` (REQ-SR-013: errors per line)."""
    errors = [
        FieldError(
            field=e.field.replace("body.", f"body.lines.{index}.", 1)
            if e.field.startswith("body.")
            else f"body.lines.{index}.{e.field}",
            code=e.code,
            message_key=e.message_key,
            params=e.params,
        )
        for e in error.errors
    ]
    return type(error)(
        params={**error.params, "line": index},
        errors=errors,
        code=error.instance_code,
        headers=error.headers,
    )


async def submit(  # noqa: PLR0913 - the order's inputs and the engine's context
    session: AsyncSession,
    subject: Subject,
    lines: Sequence[OrderLine],
    *,
    requester_id: uuid.UUID,
    on_behalf_of_id: uuid.UUID | None = None,
    channel: str,
    order_source: rules.OrderSource = rules.OrderSource.CART,
    bundle_item_id: uuid.UUID | None = None,
    source: Source,
    holders: items.PermissionHolders,
) -> OrderView:
    """One request per line and the order that groups them, all or none (REQ-SR-013 AC1).

    Each line is raised exactly as a single request is, in this transaction: limits count the
    lines raised before it (REQ-CAT-022 across lines of the same item). A line's problem is
    reported under `lines.<i>` and nothing is created. The caller commits (Idempotency-Key).
    """
    if not 1 <= len(lines) <= rules.MAX_ORDER_LINES:
        raise ValidationFailed(
            errors=[
                FieldError(
                    field="body.lines",
                    code="order_lines_count",
                    message_key="errors.field.order_lines_count",
                    params={"max": rules.MAX_ORDER_LINES},
                )
            ]
        )
    order = ServiceRequestOrder(
        id=new_id(),
        tenant_id=subject.tenant_id,
        display_id=await next_display_id(session, ORDER_PREFIX),
        requester_id=requester_id,
        submitted_by=subject.user_id,
        channel=channel,
        source=order_source.value,
        bundle_item_id=bundle_item_id,
        status=rules.OrderStatus.OPEN.value,
    )
    session.add(order)
    await session.flush()
    made: list[WorkItem] = []
    for index, line in enumerate(lines):
        values: dict[str, Any] = {
            "catalog_item_id": line.catalog_item_id,
            "answers": dict(line.answers),
            "requester_id": requester_id,
        }
        if line.quantity is not None:
            values["quantity"] = line.quantity
        if line.subject is not None:
            values["subject"] = line.subject
        if on_behalf_of_id is not None:
            values["on_behalf_of_id"] = on_behalf_of_id
        try:
            view = await request_raise.raise_record(
                session, subject, SERVICE_REQUEST, values, source=source, holders=holders
            )
        except AppError as error:
            raise _line_error(index, error) from error
        view.record.order_id = order.id
        made.append(view.record)
    # Lane A's review: a request can be born ended (a rule closing it as it is raised), and then
    # no status change ever reaches the close consumer; the order starts as its requests are.
    if (wanted := rules.status_for(c for _, c in _states(made))) is not rules.OrderStatus.OPEN:
        order.status = wanted.value
        order.closed_at = datetime.now(UTC)
    await session.flush()
    await record_event(
        session,
        OrderSubmitted(
            order_id=order.id,
            requester_id=requester_id,
            request_ids=[r.id for r in made],
            version=order.version,
        ),
        aggregate_id=order.id,
        aggregate_version=order.version,
    )
    return OrderView(order, tuple(made), 0, rules.progress(_states(made)))


def _states(records: Sequence[WorkItem]) -> list[tuple[str, StatusCategory]]:
    return [(r.status, StatusCategory(r.status_category)) for r in records]


async def _sees(session: AsyncSession, subject: Subject, record: WorkItem) -> bool:
    """Whether this reader may read the request, on the console's rules or the portal's."""
    try:
        await items.get(session, subject, SERVICE_REQUEST, record.id)
    except NotFound:
        return (
            await portal_access.readable(session, subject, record.id, SERVICE_REQUEST)
        ) is not None
    return True


async def get(session: AsyncSession, subject: Subject, order_id: uuid.UUID) -> OrderView:
    """The order and the requests the reader may see (404 when they see none and it isn't theirs).

    The counts cover only what they see (REQ-SR-013 AC2); `hidden` is how many more there are,
    never which.
    """
    order = await session.scalar(
        select(ServiceRequestOrder).where(ServiceRequestOrder.id == order_id)
    )
    if order is None:
        raise NotFound(code=ORDER_NOT_FOUND)
    children = list(
        await session.scalars(
            select(WorkItem)
            .where(WorkItem.order_id == order.id, WorkItem.deleted_at.is_(None))
            .order_by(WorkItem.created_at, WorkItem.id)
        )
    )
    seen = [c for c in children if await _sees(session, subject, c)]
    own = subject.user_id in {order.requester_id, order.submitted_by}
    if not seen and not own:
        raise NotFound(code=ORDER_NOT_FOUND)
    # The coordinator's review: how many there are beyond what you see is itself information,
    # told only to whoever raised them or may see every request (managers and admins).
    told = own or subject.broadest_scope(SERVICE_REQUEST.permission("view")) == "all"
    hidden = len(children) - len(seen) if told else None
    return OrderView(order, tuple(seen), hidden, rules.progress(_states(seen)))


async def on_child_status(envelope: EventEnvelope, session: AsyncSession) -> bool:
    """A request of an order changed status: the order closes or opens again to match.

    Idempotent (§6.5): the order's status is worked out from all its requests every time, so a
    replayed or late event changes nothing that is already right, and sends nothing then.
    Returns whether the order changed.
    """
    raw = envelope.payload.get("work_item_id")
    if raw is None:
        return False
    record = await session.get(WorkItem, uuid.UUID(str(raw)))
    if record is None or record.order_id is None:
        return False
    order = await session.scalar(
        select(ServiceRequestOrder)
        .where(ServiceRequestOrder.id == record.order_id)
        .with_for_update()
    )
    if order is None:
        return False
    categories = [
        StatusCategory(c)
        for c in await session.scalars(
            select(WorkItem.status_category).where(
                WorkItem.order_id == order.id, WorkItem.deleted_at.is_(None)
            )
        )
    ]
    wanted = rules.status_for(categories)
    if order.status == wanted.value:
        return False
    order.status = wanted.value
    order.closed_at = datetime.now(UTC) if wanted is rules.OrderStatus.CLOSED else None
    order.version += 1
    await session.flush()
    await record_event(
        session,
        OrderChanged(
            order_id=order.id,
            requester_id=order.requester_id,
            status=order.status,
            version=order.version,
        ),
        aggregate_id=order.id,
        aggregate_version=order.version,
    )
    return True


async def _order_channel(request: ChannelRequest) -> ChannelAccess | None:
    """Whoever may read the order hears it change (§8.2): the GET's own rule decides."""
    try:
        await get(request.session, request.subject, uuid.UUID(request.channel.key or ""))
    except (ValueError, NotFound):
        return None
    return ChannelAccess(presence=False)


# Here rather than in service/realtime.py: the check needs the record engine, which the realtime
# routes must not import (the test selection's import graph).
ORDER_CHANNEL = ChannelSpec(kind=ORDER_KIND, authorize=_order_channel)


async def _handle(envelope: EventEnvelope, session: AsyncSession | None) -> None:
    assert session is not None  # noqa: S101 - transactional consumer
    await on_child_status(envelope, session)


# REQ-SR-013 AC3: an order closes when its last request ends and opens again with one. It only
# mirrors the requests' own status changes, which a read-only tenant can't make anyway.
ORDER_STATUS = ConsumerSpec(
    name="work_items__order_status",
    event_types=("work_items.work_item.status_changed",),
    handler=_handle,
    when_read_only=Keep("D-201: bookkeeping, an order follows its requests' own statuses"),
)


__all__ = [
    "ORDER_CHANNEL",
    "ORDER_NOT_FOUND",
    "ORDER_PREFIX",
    "ORDER_STATUS",
    "OrderLine",
    "OrderView",
    "get",
    "on_child_status",
    "submit",
]
