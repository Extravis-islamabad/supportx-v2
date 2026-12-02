"""The preview's reader and the one requester rule, without a database (WP-060 S6, REQ-KB-047).

The rule against real rows (audience, parity with a real requester, audit, two tenants) is a DB
test: tests/db/test_knowledge_preview.py.
"""

import uuid
from datetime import date
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast

import pytest
from sqlalchemy import ColumnElement
from sqlalchemy.dialects import postgresql

from app.core.errors import PermissionDenied
from app.modules.identity_access import Subject
from app.modules.knowledge.service import articles, portal, preview
from app.modules.knowledge.service.access import requester_sees, staff_sees

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

# Never queried: the settings and placement reads are replaced below.
NO_SESSION = cast("AsyncSession", object())
TODAY = date(2026, 12, 2)
SITE, GROUP, DEPARTMENT = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


def _subject(grants: dict[str, str], *, sites: tuple[uuid.UUID, ...] = ()) -> Subject:
    return Subject.from_dict(
        {
            "tenant_id": str(uuid.uuid4()),
            "user_id": str(uuid.uuid4()),
            "role_keys": [],
            "is_tenant_admin": False,
            "grants": {p: [{"scope": s, "condition": None}] for p, s in grants.items()},
            "site_ids": [str(s) for s in sites],
            "group_ids": [str(GROUP)],
            "not_entitled": [],
        }
    )


PG = postgresql.dialect()  # type: ignore[no-untyped-call]  # SQLAlchemy dialect factory


def _sql(clause: ColumnElement[bool]) -> str:
    return str(clause.compile(dialect=PG, compile_kwargs={"literal_binds": True}))


@pytest.fixture
def requesters_on(monkeypatch: pytest.MonkeyPatch) -> Any:  # noqa: ANN401 - the settings stub
    settings = SimpleNamespace(requesters_enabled=True)

    async def settings_row(_: object) -> object:
        return settings

    monkeypatch.setattr(articles, "settings_row", settings_row)
    monkeypatch.setattr(articles, "_today", lambda: TODAY)
    return settings


def test_an_audience_becomes_a_requester_placed_there() -> None:
    reader = preview.reader_for(
        preview.Audience(site_id=SITE, group_id=GROUP, department_id=DEPARTMENT), TODAY
    )
    assert reader == articles.Reader(
        scope="own",
        group_ids=frozenset({GROUP}),
        site_ids=frozenset({SITE}),
        department_id=DEPARTMENT,
        today=TODAY,
    )


def test_an_empty_audience_is_a_requester_placed_nowhere() -> None:
    reader = preview.reader_for(preview.Audience(), TODAY)
    assert (reader.scope, reader.group_ids, reader.site_ids, reader.department_id) == (
        "own",
        frozenset(),
        frozenset(),
        None,
    )


@pytest.mark.usefixtures("requesters_on")
async def test_the_rule_is_the_requester_audience_rule() -> None:
    reader = preview.reader_for(preview.Audience(site_id=SITE, department_id=DEPARTMENT), TODAY)
    rule = await articles.reader_rule(NO_SESSION, reader)
    assert _sql(rule) == _sql(requester_sees(frozenset(), frozenset({SITE}), DEPARTMENT, TODAY))


async def test_nothing_while_requesters_are_off(requesters_on: Any) -> None:  # noqa: ANN401
    requesters_on.requesters_enabled = False
    rule = await articles.reader_rule(NO_SESSION, preview.reader_for(preview.Audience(), TODAY))
    assert _sql(rule) == "false"


async def test_a_reader_without_knowledge_reads_nothing() -> None:
    reader = articles.Reader(
        scope=None, group_ids=frozenset(), site_ids=frozenset(), department_id=None, today=TODAY
    )
    assert _sql(await articles.reader_rule(NO_SESSION, reader)) == "false"


@pytest.mark.usefixtures("requesters_on")
async def test_a_real_requester_and_their_audience_get_the_same_rule(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Parity: `reader_predicate` for a requester is `reader_rule` of where they are."""

    async def placement(_: object, __: object) -> object:
        return SimpleNamespace(department_id=DEPARTMENT)

    monkeypatch.setattr(articles, "person_placement", placement)
    requester = _subject({"knowledge.view": "own"}, sites=(SITE,))
    real = await articles.reader_predicate(NO_SESSION, requester)
    as_audience = preview.reader_for(
        preview.Audience(site_id=SITE, group_id=GROUP, department_id=DEPARTMENT), TODAY
    )
    assert _sql(real) == _sql(await articles.reader_rule(NO_SESSION, as_audience))
    assert await articles.reader_of(NO_SESSION, requester) == as_audience


def test_who_may_preview() -> None:
    for permission in ("knowledge.edit_any", "knowledge.approve", "knowledge.manage_settings"):
        assert preview.may_preview(_subject({"knowledge.view": "group", permission: "group"}))
    assert not preview.may_preview(_subject({"knowledge.view": "all", "knowledge.edit_own": "own"}))


async def test_a_requester_may_not_preview() -> None:
    requester = _subject({"knowledge.view": "own", "knowledge.edit_any": "all"})
    with pytest.raises(PermissionDenied):
        await preview.article(NO_SESSION, requester, uuid.uuid4(), preview.Audience())
    with pytest.raises(PermissionDenied):
        await preview.home(NO_SESSION, requester, preview.Audience(), language="en")


async def test_staff_without_a_previewer_right_may_not_preview_the_home() -> None:
    staff = _subject({"knowledge.view": "all", "knowledge.edit_own": "own"})
    with pytest.raises(PermissionDenied):
        await preview.home(NO_SESSION, staff, preview.Audience(), language="en")


async def test_the_home_preview_is_narrowed_to_what_the_previewer_sees_as_staff(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Lane C's #687 review: the audience's lists AND the previewer's `staff_sees`."""
    previewer = _subject({"knowledge.view": "group", "knowledge.approve": "group"})
    seen: dict[str, Any] = {}

    async def checked(_: object, audience: preview.Audience) -> articles.Reader:
        return preview.reader_for(audience, TODAY)

    async def home(_: object, reader: articles.Reader, **kw: Any) -> str:  # noqa: ANN401
        seen.update(reader=reader, **kw)
        return "lists"

    monkeypatch.setattr(preview, "_checked", checked)
    monkeypatch.setattr(portal, "home", home)
    audience = preview.Audience(site_id=SITE)
    found: object = await preview.home(NO_SESSION, previewer, audience, language="en")
    assert found == "lists"
    assert seen["reader"] == preview.reader_for(audience, TODAY)  # the one requester rule
    assert _sql(seen["within"]) == _sql(staff_sees(previewer))
    assert "tech_groups" in _sql(seen["within"])  # a group-scoped previewer is narrowed
