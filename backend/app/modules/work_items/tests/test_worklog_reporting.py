"""The worklog source withholds what the viewer may not see (REQ-RPT-017; lanes A and B). Pure."""

import asyncio
import uuid
from types import MappingProxyType
from typing import Any, cast

from app.modules.identity_access import Subject
from app.modules.identity_access.domain.policy import Grant
from app.modules.work_items.domain.types import TYPES, WorkItemTypeCode
from app.modules.work_items.service.worklog_reporting import COST, WorklogSource


def _source(field_access: dict[str, dict[str, str]], costs: bool) -> Any:  # noqa: ANN401 - the source
    grants: dict[str, tuple[Grant, ...]] = {"incidents.view": (Grant("all"),)}
    if costs:
        grants["incidents.view_costs"] = (Grant("all"),)
    subject = Subject(
        tenant_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        role_keys=frozenset(),
        is_tenant_admin=False,
        grants=MappingProxyType(grants),
        field_access=cast("Any", MappingProxyType(field_access)),
    )
    worklogs = WorklogSource(TYPES[WorkItemTypeCode.INCIDENT])
    return asyncio.run(worklogs.source(cast("Any", None), subject))


def test_a_record_field_the_viewer_may_not_see_is_withheld_as_on_the_records_source() -> None:
    """Lane A's #822 note: field rules for the type reach the worklogs' record columns."""
    source = _source({"incident": {"priority": "hidden", "category_id": "masked"}}, costs=True)
    assert {"priority", "category_id"} <= source.withheld
    assert "priority" not in source.fields.fields
    assert "priority" not in source.dimensions
    assert "owner_id" in source.fields.fields  # the worklog's own fields stay


def test_the_technician_cost_needs_view_costs_over_the_list() -> None:
    assert COST in _source({}, costs=False).withheld
    assert COST not in _source({}, costs=True).withheld
