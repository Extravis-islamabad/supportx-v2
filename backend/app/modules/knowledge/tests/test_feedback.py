"""Feedback for the article's owner (REQ-KB-070, WP-060 S5): when a vote tells the owner."""

import uuid
from datetime import UTC, datetime

import pytest

from app.modules.knowledge.domain.feedback import VoteState, is_feedback, tells_owner
from app.modules.knowledge.events import KbVoteSaved
from app.modules.knowledge.service.notifications import FEEDBACK, SOURCE
from app.shared.events import Actor, EventEnvelope

NO = VoteState(helpful=False, comment="The menu moved.")


def test_only_a_no_with_a_comment_is_feedback() -> None:
    assert is_feedback(NO)
    assert not is_feedback(VoteState(helpful=False, comment=None))
    assert not is_feedback(VoteState(helpful=True, comment="Great"))


@pytest.mark.parametrize(
    ("before", "after", "told"),
    [
        (None, NO, True),  # a first "no" with a comment
        (None, VoteState(helpful=False, comment=None), False),  # a reason only
        (None, VoteState(helpful=True, comment=None), False),  # "yes"
        (NO, NO, False),  # saved again: no spam
        (NO, VoteState(helpful=False, comment="Step 3 fails too."), True),  # a changed comment
        (NO, VoteState(helpful=True, comment=None), False),  # taken back
        (VoteState(helpful=False, comment=None), NO, True),  # a comment added later
        (VoteState(helpful=True, comment=None), NO, True),  # "no" again after "yes": said again
    ],
)
def test_the_owner_hears_once_per_voter_version_and_comment(
    before: VoteState | None, after: VoteState, told: bool
) -> None:
    assert tells_owner(before, after) is told


def _envelope(event: KbVoteSaved) -> EventEnvelope:
    return EventEnvelope(
        event_id=uuid.uuid4(),
        event_type=event.event_type,
        schema_version=event.schema_version,
        tenant_id=uuid.uuid4(),
        actor=Actor.user(uuid.uuid4()),
        occurred_at=datetime.now(UTC),
        aggregate_type=event.aggregate_type,
        aggregate_id=str(event.article_id),
        payload=event.model_dump(mode="json"),
    )


def test_only_a_vote_marked_feedback_notifies() -> None:
    article, version = uuid.uuid4(), uuid.uuid4()
    marked = KbVoteSaved(article_id=article, version_id=version, feedback=True)
    plain = KbVoteSaved(article_id=article, version_id=version)
    assert SOURCE.events_for(_envelope(marked)) == (FEEDBACK,)
    assert SOURCE.events_for(_envelope(plain)) == ()
    assert KbVoteSaved.event_type in SOURCE.event_types
    event = next(e for e in SOURCE.events if e.code == FEEDBACK)
    assert event.default.enabled
    assert event.default.recipients == ("owner",)
