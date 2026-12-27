"""The requester's status panel over HTTP (R-08, D-241): one model for incidents and requests."""

from datetime import UTC, datetime

from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.work_items.infra.models import WorkItem
from app.modules.work_items.service.portal_panel import panel_of


class PortalPanelOut(BaseModel):
    """Where the request stands, as its requester's side may see it (names only, no contacts)."""

    priority: str = Field(description="The priority code (the page shows its label).")
    due_at: datetime | None = Field(
        description="When it should be done: always shown to the requester (D-241)."
    )
    late: bool = Field(
        description="The due time has passed and it is still open: the page says it is taking "
        "longer than expected, beside the original due time (never an overdue duration)."
    )
    technician: str | None = Field(description="Who has it: a name only, or none yet.")
    group: str | None = Field(description="The support group's name, if any.")
    site: str | None = Field(description="The site's name, if any.")
    raised_at: datetime
    raised_for: str | None = Field(description="Whom it was raised for, when not the requester.")


async def panel_out(session: AsyncSession, record: WorkItem) -> PortalPanelOut:
    """The panel of one record, now."""
    found = await panel_of(session, record, now=datetime.now(UTC))
    return PortalPanelOut(
        priority=found.priority,
        due_at=found.due_at,
        late=found.late,
        technician=found.technician,
        group=found.group,
        site=found.site,
        raised_at=found.raised_at,
        raised_for=found.raised_for,
    )


__all__ = ["PortalPanelOut", "panel_out"]
