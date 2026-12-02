"""When a reader's vote is feedback for the article's owner (REQ-KB-070, WP-060 S5).

Feedback is a "not helpful" vote with a comment; a "yes", or a "no" with only a reason, counts
in the scores but tells nobody. One vote per reader and version is changed in place (REQ-KB-069
AC2), so the owner hears of it once per voter and version, and again only when what the reader
said changes: a new comment, an edited one, or "no" with a comment again after it was taken back.
Saving the same words again, or only changing the reason, tells nobody.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class VoteState:
    """What one vote says: helpful or not, and the comment (already trimmed, None if empty)."""

    helpful: bool
    comment: str | None


def is_feedback(vote: VoteState) -> bool:
    """A "no" with a comment."""
    return not vote.helpful and bool(vote.comment)


def tells_owner(before: VoteState | None, after: VoteState) -> bool:
    """Whether saving `after` over `before` (None: a first vote) notifies the owner."""
    if not is_feedback(after):
        return False
    return before is None or not is_feedback(before) or before.comment != after.comment
