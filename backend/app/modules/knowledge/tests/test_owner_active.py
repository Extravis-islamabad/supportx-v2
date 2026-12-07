"""A topic owner who may not act now decides nothing by being named (D-209; #798's Subject.active).

`may_approve` and `may_withdraw` let a topic's owner act with no permission, and `sees_drafts`
shows drafts to their author and owners, all matched by ID. A blocked or deactivated person's
subject keeps their ID with nothing in it: being named must not be enough on its own.
"""

import uuid
from types import MappingProxyType, SimpleNamespace
from typing import Any

from app.modules.identity_access import Subject
from app.modules.knowledge.service.access import may_approve, may_withdraw, sees_drafts


def _subject(user_id: uuid.UUID, *, active: bool) -> Subject:
    return Subject(
        tenant_id=uuid.uuid4(),
        user_id=user_id,
        role_keys=frozenset(),
        is_tenant_admin=False,
        grants=MappingProxyType({}),
        active=active,
    )


def _owned_by(owner: uuid.UUID) -> tuple[Any, Any]:  # Any: stand-ins for the rows read by ID
    topic = SimpleNamespace(owner_id=owner)
    article = SimpleNamespace(owner_id=owner, created_by=owner)
    return article, topic


def test_the_named_owner_acts_only_while_they_may_act() -> None:
    owner = uuid.uuid4()
    article, topic = _owned_by(owner)
    active, blocked = _subject(owner, active=True), _subject(owner, active=False)
    assert may_approve(active, article, topic)
    assert may_withdraw(active, article, topic)
    assert sees_drafts(active, article, topic)
    assert not may_approve(blocked, article, topic)
    assert not may_withdraw(blocked, article, topic)
    assert not sees_drafts(blocked, article, topic)
