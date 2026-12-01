"""The visibility port's checks that need no database (WP-060 S1).

The rules themselves (audience, expiry, two tenants, parity with the API) are DB tests:
tests/db/test_knowledge_visibility.py.
"""

import uuid
from typing import TYPE_CHECKING, cast

import pytest
from sqlalchemy import Select

from app.core.errors import ValidationFailed
from app.modules.identity_access import Subject
from app.modules.knowledge import (
    MAX_READABLE_IDS,
    published_versions,
    readable_article_ids,
    visible_article_ids,
)
from app.modules.knowledge.service import visibility

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

# Never touched: every case here returns or raises before the first query.
NO_SESSION = cast("AsyncSession", object())


def _subject(*, view: bool) -> Subject:
    return Subject.from_dict(
        {
            "tenant_id": str(uuid.uuid4()),
            "user_id": str(uuid.uuid4()),
            "role_keys": [],
            "is_tenant_admin": False,
            "grants": {"knowledge.view": [{"scope": "group", "condition": None}]} if view else {},
            "site_ids": [],
            "group_ids": [],
            "not_entitled": [],
        }
    )


def _matches_nothing(statement: Select[uuid.UUID]) -> bool:
    sql = str(statement)
    return "WHERE false" in sql


async def test_more_than_500_ids_is_refused_whatever_the_rights() -> None:
    ids = [uuid.uuid4() for _ in range(MAX_READABLE_IDS + 1)]
    with pytest.raises(ValidationFailed) as refused:
        await readable_article_ids(NO_SESSION, _subject(view=False), ids)
    (error,) = refused.value.errors
    assert (error.code, error.params) == ("too_many_values", {"max": MAX_READABLE_IDS})


async def test_500_ids_and_repeats_are_allowed() -> None:
    one = uuid.uuid4()
    many = [uuid.uuid4() for _ in range(MAX_READABLE_IDS - 1)]
    # 501 entries, 500 distinct: the cap counts distinct IDs. No right: an empty set.
    assert await readable_article_ids(NO_SESSION, _subject(view=False), [one, one, *many]) == set()


async def test_no_view_right_gives_an_empty_select_and_set() -> None:
    subject = _subject(view=False)
    assert _matches_nothing(await visible_article_ids(NO_SESSION, subject))
    assert await readable_article_ids(NO_SESSION, subject, [uuid.uuid4()]) == set()


async def test_no_knowledge_feature_gives_an_empty_select_and_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[object] = []

    async def no_plan(tenant_id: uuid.UUID, feature: object) -> bool:
        del tenant_id
        asked.append(feature)
        return False

    monkeypatch.setattr(visibility, "has_feature", no_plan)
    subject = _subject(view=True)
    assert _matches_nothing(await visible_article_ids(NO_SESSION, subject))
    assert await readable_article_ids(NO_SESSION, subject, [uuid.uuid4()]) == set()
    assert asked == ["knowledge", "knowledge"]


async def test_no_ids_asks_nothing() -> None:
    assert await readable_article_ids(NO_SESSION, _subject(view=True), []) == set()


async def test_published_versions_has_the_same_cap_and_no_right_rule() -> None:
    ids = [uuid.uuid4() for _ in range(MAX_READABLE_IDS + 1)]
    with pytest.raises(ValidationFailed):
        await published_versions(NO_SESSION, _subject(view=True), ids)
    assert await published_versions(NO_SESSION, _subject(view=False), ids[:3]) == {}
    assert await published_versions(NO_SESSION, _subject(view=True), []) == {}
