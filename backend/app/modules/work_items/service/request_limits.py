"""How often a person may request an item (REQ-CAT-022): checked at submit.

An item may allow at most N requests per person within D days (the person the request is for:
on behalf of someone, else the requester). Requests cancelled or rejected do not count. Over the
limit the item says what happens:

- "refuse": the request is refused, naming the person's most recent one when the asker may see
  it, else with a generic message (AC1);
- "extra_approval": it is accepted with one more approval stage, by the requested-for person's
  manager (AC2). An item with stages gets that stage last; a single-stage item runs on the
  stages engine with its own stage first; an item with no approval gets the manager's.
"""

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import FieldError, NotFound, ValidationFailed
from app.modules import service_catalog
from app.modules.identity_access import Subject
from app.modules.work_items.domain.lifecycle import StatusCategory
from app.modules.work_items.domain.service_requests import ApprovalStatus
from app.modules.work_items.domain.types import TYPES, WorkItemTypeCode
from app.modules.work_items.infra.models import WorkItem
from app.modules.work_items.service import work_items as items

REFUSE = "refuse"
EXTRA_APPROVAL = "extra_approval"
REACHED = "catalog_item_limit_reached"
_MANAGER = "requested_for_manager"


async def _earlier(
    session: AsyncSession, item_id: uuid.UUID, person: uuid.UUID, days: int
) -> tuple[int, WorkItem | None]:
    """How many requests for the item the person has in the period, and the latest one."""
    since = datetime.now(UTC) - timedelta(days=days)
    counted = select(WorkItem).where(
        WorkItem.type == WorkItemTypeCode.SERVICE_REQUEST.value,
        WorkItem.catalog_item_id == item_id,
        WorkItem.deleted_at.is_(None),
        WorkItem.created_at >= since,
        func.coalesce(WorkItem.on_behalf_of_id, WorkItem.requester_id) == person,
        WorkItem.status_category != StatusCategory.CANCELED.value,
        or_(
            WorkItem.approval_status.is_(None),
            WorkItem.approval_status != ApprovalStatus.REJECTED.value,
        ),
    )
    rows = list(await session.scalars(counted.order_by(WorkItem.created_at.desc())))
    return len(rows), (rows[0] if rows else None)


async def _seen_by(session: AsyncSession, subject: Subject, record: WorkItem | None) -> str | None:
    """The earlier request's number, only when the asker may open it (the coordinator)."""
    if record is None:
        return None
    try:
        await items.visible_record(
            session, subject, TYPES[WorkItemTypeCode.SERVICE_REQUEST], record.id
        )
    except NotFound:
        return None
    return record.display_id


def _with_extra_stage(item: service_catalog.RequestItem) -> service_catalog.RequestItem:
    """The item's approval, with one more stage by the requested-for person's manager."""
    extra = service_catalog.StageSpec(approvers=(service_catalog.ApproverSpec(_MANAGER),))
    if item.needs_approval and item.uses_stages:
        return replace(item, stages=(*item.stages, extra))
    if item.needs_approval:
        first = service_catalog.StageSpec(
            approvers=tuple(
                service_catalog.ApproverSpec(_MANAGER)
                if is_manager
                else service_catalog.ApproverSpec("person", person_id=person_id)
                for is_manager, person_id in item.approvers
            ),
            backup_id=item.backup_id,
            self_approval=item.self_approval,
            comments_required=item.comments_required,
        )
        return replace(item, stages=(first, extra), uses_stages=True)
    # On the stages engine even here: the extra stage never takes the item's self-approval, so a
    # manager asking for their own report cannot approve it themselves (lane B, #735).
    return replace(item, needs_approval=True, uses_stages=True, stages=(extra,))


async def apply(
    session: AsyncSession, subject: Subject, item: service_catalog.RequestItem, person: uuid.UUID
) -> service_catalog.RequestItem:
    """The item as this request takes it: as is, with an extra stage, or refused (422)."""
    if item.request_limit is None or item.request_limit_days is None:
        return item
    # Two submits at the limit would both count below it: one at a time per tenant, item and person,
    # until the transaction ends (lane B, #735).
    key = f"cat022:{subject.tenant_id}:{item.item_id}:{person}"  # tenant too: no cross-tenant clash
    await session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(key, 0))))
    count, latest = await _earlier(session, item.item_id, person, item.request_limit_days)
    if count < item.request_limit:
        return item
    if item.over_limit == EXTRA_APPROVAL:
        return _with_extra_stage(item)
    # Detailed only when the asker may see the earlier request; otherwise fully generic (no
    # number, count or period), so asking on behalf never reveals someone's requests (the
    # coordinator's ruling on #735). The code is the same either way.
    named = await _seen_by(session, subject, latest)
    raise ValidationFailed(
        errors=[
            FieldError(
                field="body.catalog_item_id",
                code=REACHED,
                message_key=f"errors.field.{REACHED}" + ("" if named else "_unnamed"),
                params=(
                    {"earlier": named, "limit": item.request_limit, "days": item.request_limit_days}
                    if named
                    else {}
                ),
            )
        ]
    )
