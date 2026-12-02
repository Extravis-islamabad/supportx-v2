"""The survey_results live list: scope `all` without a rule only (SV2; lane C's report sources)."""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.modules.work_items.service.realtime import SURVEY_RESULTS_LIST
from app.modules.work_items.service.surveys import VIEW_RESULTS

TENANT = uuid.uuid4()


@dataclass(frozen=True)
class _Grant:
    scope: str
    condition: Any = None  # filter DSL tree or None, as the real grant


@dataclass(frozen=True)
class _Subject:
    grants: Mapping[str, Sequence[_Grant]]
    tenant_id: uuid.UUID = TENANT
    user_id: uuid.UUID = field(default_factory=uuid.uuid4)
    site_ids: frozenset[uuid.UUID] = frozenset({uuid.uuid4()})
    group_ids: frozenset[uuid.UUID] = frozenset({uuid.uuid4()})


def _names(*grants: _Grant) -> list[str]:
    subject = _Subject(grants={VIEW_RESULTS: grants} if grants else {})
    return [c.name for c in SURVEY_RESULTS_LIST.channels_for(subject, TENANT)]


def test_all_scope_follows_the_one_list_channel() -> None:
    assert _names(_Grant("all")) == [f"t:{TENANT}:queue:survey_results"]


def test_narrower_rule_bound_or_no_grant_follows_nothing() -> None:
    # Results carry no record to scope by: never a group, site, own or signal channel.
    assert _names(_Grant("group")) == []
    assert _names(_Grant("site")) == []
    assert _names(_Grant("own")) == []
    assert _names(_Grant("all", condition={"field": "type", "op": "eq", "value": "x"})) == []
    assert _names() == []
