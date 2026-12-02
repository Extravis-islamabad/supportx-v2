"""Requesters get reader-shaped knowledge answers (WP-060 S2). Pure: no database.

A requester's article, list line and version come from their own schemas, never the staff ones
with fields nulled, so nothing about an article's upkeep (owner, audience, review and expiry
dates, rights, workflow state, notes) is in the JSON at all.
"""

import uuid
from datetime import UTC, date, datetime
from typing import Any

from app.modules.identity_access import Subject
from app.modules.knowledge.api.links import PortalLinkedArticleOut
from app.modules.knowledge.api.routes import (
    ArticleReadOut,
    ArticleRowOut,
    PortalArticleOut,
    PortalArticleRowOut,
    ReaderVersionOut,
    VersionOut,
    reader_shaped,
)
from app.modules.knowledge.infra.models import KbArticle, KbArticleVersion, KbTopic
from app.modules.knowledge.service.articles import ArticleView

STAFF_ONLY = {
    "owner_id",
    "owner_name",
    "audience",
    "review_on",
    "expires_on",
    "expired",
    "review_due",
    "withdrawn",
    "withdrawn_reason",
    "drafts",
    "can_edit",
    "can_approve",
    "can_withdraw",
    "self_approval_blocked",
    "author_id",
    "author_name",
    "status",
    "internal_note",
    "reject_reason",
    "change_note",
}
NOW = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def _subject(scope: str) -> Subject:
    return Subject.from_dict(
        {
            "tenant_id": str(uuid.uuid4()),
            "user_id": str(uuid.uuid4()),
            "role_keys": ["requester" if scope == "own" else "technician"],
            "is_tenant_admin": False,
            "grants": {"knowledge.view": [{"scope": scope, "condition": None}]},
            "site_ids": [],
            "group_ids": [],
            "not_entitled": [],
        }
    )


def _view() -> ArticleView:
    article = KbArticle(
        id=uuid.uuid4(),
        display_id="KB-4",
        topic_id=uuid.uuid4(),
        type_code="how_to",
        owner_id=uuid.uuid4(),
        default_language="en",
        review_on=date(2027, 1, 1),
        expires_on=date(2028, 1, 1),
        featured=True,
        version=3,
        created_at=NOW,
        updated_at=NOW,
    )
    version = KbArticleVersion(
        id=uuid.uuid4(),
        article_id=article.id,
        language="en",
        number=2,
        status="published",
        title="Connect to the VPN",
        body_html="<p>Open the VPN app.</p>",
        keywords=["vpn"],
        change_note="Steps for the new client",
        internal_note="Ask the network team before changing",
        reject_reason=None,
        version=1,
        updated_at=NOW,
        published_at=NOW,
    )
    return ArticleView(
        article=article,
        topic=KbTopic(id=article.topic_id),
        published={"en": version},
        drafts={},
        can_edit=False,
        expired=False,
        review_due=False,
    )


def _keys(value: Any) -> set[str]:  # noqa: ANN401 - any JSON
    """Every key anywhere in a JSON value."""
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in _keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in _keys(v)}
    return set()


def test_requesters_are_reader_shaped_and_staff_are_not() -> None:
    assert reader_shaped(_subject("own"))
    assert not reader_shaped(_subject("group"))
    assert not reader_shaped(_subject("all"))


def test_a_requesters_article_has_no_staff_field_and_keeps_what_readers_need() -> None:
    out = PortalArticleOut.of(_view()).model_dump(mode="json")
    assert not _keys(out) & STAFF_ONLY
    assert out["display_id"] == "KB-4"
    assert out["published"]["en"]["title"] == "Connect to the VPN"
    assert out["published"]["en"]["body_html"] == "<p>Open the VPN app.</p>"
    assert out["published"]["en"]["published_at"] is not None
    assert out["my_vote"] is None


def test_reader_rows_and_versions_have_no_staff_field() -> None:
    row = PortalArticleRowOut(
        id=uuid.uuid4(),
        display_id="KB-4",
        topic_id=uuid.uuid4(),
        type_code="how_to",
        language="en",
        title="Connect to the VPN",
        updated_at=NOW,
    )
    assert not _keys(row.model_dump(mode="json")) & STAFF_ONLY
    version = ReaderVersionOut.of(_view().published["en"])
    assert not _keys(version.model_dump(mode="json")) & STAFF_ONLY
    linked = PortalLinkedArticleOut(
        link_id=uuid.uuid4(), linked_at=NOW, article=PortalArticleOut.of(_view())
    )
    assert not _keys(linked.model_dump(mode="json")) & (STAFF_ONLY | {"source"})


def test_each_reader_field_has_the_staff_fields_name_and_type() -> None:
    """A staff answer reads as a reader's too (the portal's client types rely on it)."""
    pairs = (
        (PortalArticleOut, ArticleReadOut),
        (PortalArticleRowOut, ArticleRowOut),
        (ReaderVersionOut, VersionOut),
    )
    for reader, staff in pairs:
        for name, field in reader.model_fields.items():
            if name == "published":  # dict of ReaderVersionOut vs VersionOut, checked above
                continue
            assert name in staff.model_fields, (reader.__name__, name)
            assert field.annotation == staff.model_fields[name].annotation, (reader.__name__, name)
