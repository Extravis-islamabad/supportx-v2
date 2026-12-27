"""A removed role holder's approval leaves their inbox and the record live (0243; lane B's 5).

No I/O: the realtime route for the "closed" approval event a removal writes. The person's
personal channel says their approvals changed (the console's drawer refetches, so the row and
the counter drop), and the record's channel says its approvals changed (the panel refetches).
"""

import uuid
from datetime import UTC, datetime
from typing import Any

from app.modules.work_items.events import WorkItemApprovalChanged
from app.modules.work_items.service.realtime import (
    APPROVALS_CHANGED,
    MY_APPROVALS_CHANGED,
    _approval_changed,
)
from app.shared.events import Actor, EventEnvelope


def _closed(tenant: uuid.UUID, record: uuid.UUID, approver: uuid.UUID) -> EventEnvelope:
    return EventEnvelope(
        event_id=uuid.uuid4(),
        event_type=WorkItemApprovalChanged.event_type,
        schema_version=1,
        tenant_id=tenant,
        occurred_at=datetime.now(UTC),
        actor=Actor.system("work_items"),
        aggregate_type="work_item",
        aggregate_id=str(record),
        payload={
            "work_item_id": str(record),
            "type": "change",
            "approval_id": str(uuid.uuid4()),
            "approver_id": str(approver),
            "state": "not_needed",
            "change": "closed",
        },
    )


async def test_the_removed_person_and_the_record_hear_it_with_ids_only() -> None:
    tenant, record, person = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    effects = await _approval_changed(
        _closed(tenant, record, person),
        None,  # type: ignore[arg-type]  # the route never touches the session
    )
    by_type: dict[str, list[Any]] = {}
    for p in effects.publications:
        by_type.setdefault(p.type, []).append(p)
    (told,) = by_type[MY_APPROVALS_CHANGED]  # theirs alone, never a broadcast
    assert str(person) in str(told.channel)
    assert any(str(record) in str(p.channel) for p in by_type[APPROVALS_CHANGED])
