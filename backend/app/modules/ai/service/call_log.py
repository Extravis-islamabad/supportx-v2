"""The AI call log for admins (REQ-AI-033; WP-059a S4).

Reading it needs `ai.view_logs`, a permission of its own (never a vendor support account's), and
opening one entry is audited by the route (who and when). The list filters by feature, person,
status, outcome and time, newest first, with a cursor. The text in it is what the log keeps:
masked always, and gone after the retention period or when the tenant keeps no text.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound
from app.modules.ai.infra.models import AiCall
from app.shared.api.filters import FieldType, FilterField, ResourceFields
from app.shared.api.listing import ListQuery, PageResult, paginate

CALL_FIELDS = ResourceFields(
    name="ai_calls",
    fields={
        "id": FilterField(AiCall.id, FieldType.UUID),
        "feature": FilterField(AiCall.feature, FieldType.STRING),
        "user_id": FilterField(AiCall.user_id, FieldType.UUID),
        "provider": FilterField(AiCall.provider, FieldType.STRING),
        "status": FilterField(AiCall.status, FieldType.STRING),
        "outcome": FilterField(AiCall.outcome, FieldType.STRING),
        "record_type": FilterField(AiCall.record_type, FieldType.STRING),
        "record_id": FilterField(AiCall.record_id, FieldType.UUID),
        "created_at": FilterField(AiCall.created_at, FieldType.DATETIME, sortable=True),
    },
    id_column=AiCall.id,
    default_sort=("-created_at",),
)


async def list_calls(session: AsyncSession, query: ListQuery) -> PageResult[AiCall]:
    """One page of the tenant's AI calls, newest first (filters on the listed fields)."""
    return await paginate(session, select(AiCall), query)


async def get_call(session: AsyncSession, call_id: uuid.UUID) -> AiCall:
    """One call of the tenant (404 otherwise)."""
    found: AiCall | None = await session.get(AiCall, call_id)
    if found is None:
        raise NotFound(code="ai_call_not_found")
    return found
