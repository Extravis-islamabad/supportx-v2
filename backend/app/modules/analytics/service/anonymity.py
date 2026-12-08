"""Runs over anonymous survey results are audited (D-202, Haider's item 42).

Who ran it, over which source and surveys, with which filters and groupings: IDs and codes only,
never an answer or a name. Only for a run that can include an anonymous survey (the source's
SmallGroups with whole weeks, not pinned to surveys that are not anonymous). The run endpoint
records it in the request; every file (exports, scheduled and e-mailed reports) when it is built.
"""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.analytics.domain.definition import ReportDefinition
from app.modules.analytics.service.compiler import filter_conditions, pinned_to
from app.modules.audit import AuditActorType, RequestFacts, record
from app.shared.reporting import ReportingSource

ACTION = "report.anonymous_survey_run"


def anonymous_run(definition: ReportDefinition, source: ReportingSource) -> dict[str, Any] | None:
    """The audit details of a run that can include an anonymous survey, else None."""
    small = source.small_groups
    tree = definition.filter_json()
    if small is None or not small.whole_weeks or pinned_to(tree, small.exempt):
        return None
    field = small.exempt[0] if small.exempt is not None else None
    surveys: set[str] = set()
    for condition in filter_conditions(tree):
        if field is not None and condition.get("field") == field:
            value = condition.get("value")
            surveys |= {str(v) for v in value} if isinstance(value, list) else {str(value)}
    return {
        "entity": source.entity,
        "surveys": sorted(surveys),
        "filter": tree,
        "group_by": [g.field for g in definition.group_by],
        "measures": list(definition.measures),
    }


async def audit_anonymous_run(  # noqa: PLR0913 - the run and who ran it, keyword-only
    session: AsyncSession,
    *,
    definition: ReportDefinition,
    source: ReportingSource,
    facts: RequestFacts,
    via: str,
    actor: tuple[AuditActorType, Any] | None = None,
) -> None:
    """Record the run when it can include an anonymous survey (`via`: screen or file)."""
    details = anonymous_run(definition, source)
    if details is None:
        return
    await record(
        session,
        action_code=ACTION,
        facts=facts,
        actor=actor,
        object_type="report_source",
        object_id=None,
        details={**details, "via": via},
    )
