"""The articles a requester read before reporting (WP-060 S3; REQ-KB-083): pure parts."""

import uuid

from app.modules.knowledge.service.links import (
    READ_ARTICLES_MAX,
    REPORT_RECORD_TYPES,
    readable_order,
)


def test_each_article_once_in_the_order_read() -> None:
    first, second = uuid.uuid4(), uuid.uuid4()
    assert readable_order([first, second, first, second]) == [first, second]


def test_at_most_what_one_visit_remembers() -> None:
    many = [uuid.uuid4() for _ in range(READ_ARTICLES_MAX + 3)]
    assert readable_order(many) == many[:READ_ARTICLES_MAX]
    assert readable_order([]) == []


def test_release_one_covers_incidents_only() -> None:
    # Q5 (2026-12-02): service requests wait for their own records-port facts.
    assert frozenset({"incident"}) == REPORT_RECORD_TYPES
