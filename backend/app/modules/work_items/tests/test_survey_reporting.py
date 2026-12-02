"""Who may report on survey results (lane C, D-195). Pure: no database."""

import uuid
from typing import Any

from app.modules.identity_access import Subject
from app.modules.work_items.service.survey_reporting import may_report


def _subject(grants: list[dict[str, Any]]) -> Subject:
    return Subject.from_dict(
        {
            "tenant_id": str(uuid.uuid4()),
            "user_id": str(uuid.uuid4()),
            "role_keys": ["service_desk_manager"],
            "is_tenant_admin": False,
            "grants": {"surveys.view_results": grants} if grants else {},
            "site_ids": [],
            "group_ids": [],
            "not_entitled": [],
        }
    )


def test_only_a_plain_scope_all_grant_reports_on_survey_results() -> None:
    """Results carry no record, so a grant's condition can't be applied: none is assumed."""
    assert may_report(_subject([{"scope": "all", "condition": None}]))
    assert not may_report(_subject([]))
    rule_bound = {"scope": "all", "condition": {"field": "priority", "op": "eq", "value": "p1"}}
    assert not may_report(_subject([rule_bound]))
