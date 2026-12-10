"""What an API process makes of the stored licence decision (WP-013 S2b-3; lane C, 12-11)."""

from datetime import UTC, datetime, timedelta

from app.modules.licensing.domain.stored_decision import (
    NOTHING,
    STALE_AFTER,
    STATE_MISSING,
    UNVERIFIED,
    Applied,
    Read,
    Stored,
    apply,
)

NOW = datetime(2027, 2, 1, 9, 0, tzinfo=UTC)
FRESH = NOW - timedelta(minutes=5)


def _apply(
    *,
    activated: bool = True,
    read: Read = Read.FOUND,
    stored: Stored | None = None,
    last_known: Applied | None = None,
    mismatch_since: datetime | None = None,
    now: datetime = NOW,
) -> Applied:
    return apply(
        activated=activated,
        read=read,
        stored=stored,
        last_known=last_known,
        mismatch_since=mismatch_since,
        now=now,
    )


def test_before_activation_nothing_applies() -> None:
    assert _apply(activated=False, read=Read.MISSING) is NOTHING


def test_a_deleted_row_after_activation_is_read_only() -> None:
    """Lane C (1): deleting the row must not delete the verdict."""
    applied = _apply(read=Read.MISSING)
    assert (applied.read_only, applied.reasons) == (True, (STATE_MISSING,))


def test_an_unreadable_row_keeps_the_last_known_state_never_active() -> None:
    known = Applied(read_only=True, reasons=("key_mismatch",))
    assert _apply(read=Read.UNREADABLE, last_known=known) is known
    cold = _apply(read=Read.UNREADABLE)  # a pod's cold start, nothing known: grace, not active
    assert (cold.read_only, cold.reasons, cold.degraded_since) == (False, (UNVERIFIED,), NOW)


def test_a_stopped_worker_leads_to_grace_then_read_only() -> None:
    """Lane C (2): a decision older than three intervals vouches for nothing."""
    decided = NOW - STALE_AFTER - timedelta(seconds=1)
    stale = _apply(stored=Stored("active", (), decided))
    assert (stale.read_only, stale.reasons, stale.degraded_since) == (False, (UNVERIFIED,), decided)
    # The grace clock starts at `decided_at`; the licence's grace_days then make it read-only
    # (Entitlement.status with degraded_since), exactly as for any other degraded binding.
    still_fresh = _apply(stored=Stored("active", (), NOW - STALE_AFTER + timedelta(seconds=1)))
    assert still_fresh.nothing


def test_a_fresh_decision_applies_as_the_worker_made_it() -> None:
    read_only = _apply(stored=Stored("read_only", ("cluster_changed",), FRESH))
    assert (read_only.read_only, read_only.reasons) == (True, ("cluster_changed",))
    since = NOW - timedelta(days=2)
    grace = _apply(stored=Stored("grace", ("cluster_unverified",), FRESH), mismatch_since=since)
    assert (grace.read_only, grace.degraded_since) == (False, since)
    assert _apply(stored=Stored("active", (), FRESH)).nothing


def test_activated_with_no_decision_yet_is_grace_not_active() -> None:
    just_initialised = _apply(stored=Stored(None, (), None))
    assert (just_initialised.reasons, just_initialised.degraded_since) == ((UNVERIFIED,), NOW)


def test_with_no_decision_grace_runs_from_when_the_licence_was_stored_so_it_ends() -> None:
    """Lane C's #893 blocker: never from `now`, which each 30 s read would move on for ever."""
    stored_at = NOW - timedelta(days=1)  # imported a day ago; the worker never ran
    later = _apply(stored=Stored(None, (), None, since=stored_at), now=NOW)
    assert later.degraded_since == stored_at
    much_later = _apply(stored=Stored(None, (), None, since=stored_at), now=NOW + timedelta(days=9))
    assert much_later.degraded_since == stored_at  # the same anchor: the grace period can end
