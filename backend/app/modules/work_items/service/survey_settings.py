"""The tenant's survey settings (D-199): the fewest responses an anonymous survey's report shows.

One row, made on the first change; reading never writes (5 until then). Changing needs
`surveys.manage`; the route audits it, field history records it here and the outbox event
reloads open settings pages. Lane C's report sources read the value through
`surveys.anonymous_min_group`.
"""

from collections.abc import Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SESSION_TENANT_KEY
from app.core.errors import PermissionDenied
from app.modules.identity_access import Subject
from app.modules.work_items.domain import surveys as rules
from app.modules.work_items.events import WorkItemSurveySettingsChanged
from app.modules.work_items.infra.models import WorkItemSurveySettings
from app.modules.work_items.service import work_items as items
from app.modules.work_items.service.surveys import MANAGE
from app.shared.events import record_event
from app.shared.history import Change, Source, record_changes, stale_version

RECORD_TYPE = "work_item_survey_settings"
FIELD = "anonymous_min_group"


async def read(session: AsyncSession) -> WorkItemSurveySettings:
    """The tenant's settings; the defaults (version 1, not stored) before the first change."""
    row: WorkItemSurveySettings | None = await session.scalar(select(WorkItemSurveySettings))
    if row is not None:
        return row
    return WorkItemSurveySettings(
        tenant_id=session.info[SESSION_TENANT_KEY].tenant_id,
        anonymous_min_group=rules.ANONYMOUS_MIN_GROUP_DEFAULT,
        version=1,
    )


async def update(
    session: AsyncSession,
    subject: Subject,
    *,
    expected_version: int,
    values: Mapping[str, Any],
    source: Source,
) -> WorkItemSurveySettings:
    """Change what is sent (If-Match); unchanged input keeps the version."""
    if not subject.holds(MANAGE):
        raise PermissionDenied(params={"permission": MANAGE, "reason": "no_permission"})
    wanted = values.get(FIELD)
    if FIELD in values and not (
        isinstance(wanted, int)
        and not isinstance(wanted, bool)
        and rules.ANONYMOUS_MIN_GROUP_MIN <= wanted <= rules.ANONYMOUS_MIN_GROUP_MAX
    ):
        raise items.field_errors([(FIELD, "out_of_range")])
    await session.execute(
        insert(WorkItemSurveySettings)
        .values(tenant_id=session.info[SESSION_TENANT_KEY].tenant_id)
        .on_conflict_do_nothing(index_elements=["tenant_id"])
    )
    row = await session.scalar(select(WorkItemSurveySettings).with_for_update())
    assert row is not None  # noqa: S101 - inserted just above (RLS: this tenant's row only)
    if row.version != expected_version:
        raise await stale_version(
            session,
            row,
            expected_version=expected_version,
            record_type=RECORD_TYPE,
            record_id=row.tenant_id,
        )
    if not isinstance(wanted, int) or row.anonymous_min_group == wanted:
        return row  # not sent (a sent value is an int in range, checked above), or unchanged
    before = row.anonymous_min_group
    row.anonymous_min_group = wanted
    row.version += 1
    await session.flush()
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=row.tenant_id,
        version=row.version,
        kind="updated",
        changes=[Change(FIELD, str(before), str(row.anonymous_min_group))],
        source=source,
    )
    await record_event(
        session,
        WorkItemSurveySettingsChanged(changed_fields=[FIELD]),
        aggregate_id=row.tenant_id,
        aggregate_version=row.version,
    )
    return row


__all__ = ["FIELD", "read", "update"]
