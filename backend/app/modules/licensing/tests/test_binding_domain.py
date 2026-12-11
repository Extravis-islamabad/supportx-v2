"""The binding decision (WP-013 S2b-3; lane C's conditions): keystore rules and transitions."""

from app.modules.licensing.domain.binding import (
    CoreVerdict,
    Decision,
    State,
    Transition,
    changed,
    decide,
    transitions,
)

ID = "0b9c4f1e-7d2a-4c11-9e21-5a6b7c8d9e21"
OLD, NEW = "h:" + "ab" * 32, "h:" + "cd" * 32
ACTIVE = CoreVerdict(State.ACTIVE, ())


def test_an_active_verdict_with_its_seal_stays_active() -> None:
    decision = decide(ACTIVE, activated=True, seal_error=None, cluster_hash=OLD)
    assert (decision.state, decision.reasons, decision.writable) == (State.ACTIVE, (), True)


def test_a_seal_secret_gone_after_activation_is_read_only_at_once() -> None:
    decision = decide(ACTIVE, activated=True, seal_error="missing", cluster_hash=OLD)
    assert (decision.state, decision.reasons) == (State.READ_ONLY, ("keystore_missing",))
    assert not decision.writable


def test_before_activation_a_missing_seal_is_nothing() -> None:
    decision = decide(ACTIVE, activated=False, seal_error="missing", cluster_hash=OLD)
    assert decision.state is State.ACTIVE


def test_an_unreadable_seal_is_an_alert_never_a_state_change() -> None:
    for error in ("timeout", "forbidden", "bad_answer", "unreachable"):
        decision = decide(ACTIVE, activated=True, seal_error=error, cluster_hash=OLD)
        assert (decision.state, decision.reasons) == (State.ACTIVE, ("keystore_unverified",))


def test_the_cores_read_only_reasons_are_kept_and_not_repeated() -> None:
    verdict = CoreVerdict(State.READ_ONLY, ("cluster_changed",))
    decision = decide(verdict, activated=True, seal_error="missing", cluster_hash=NEW)
    assert decision.reasons == ("cluster_changed", "keystore_missing")


def test_a_cluster_change_is_audited_once_with_hashes_only() -> None:
    first = Decision(State.ACTIVE, (), cluster_hash=OLD)
    changed_now = Decision(State.READ_ONLY, ("cluster_changed",), cluster_hash=NEW)
    found = transitions(first, changed_now, installation_id=ID, activated_cluster_hash=OLD)
    assert found == [
        Transition(
            "licensing.cluster_changed",
            {"installation_id": ID, "from_hash": OLD, "to_hash": NEW},
        )
    ]
    # The next checks while still changed write nothing more (lane C: transitions only).
    again = transitions(changed_now, changed_now, installation_id=ID, activated_cluster_hash=OLD)
    assert again == []


def test_three_checks_with_the_keystore_missing_write_one_entry() -> None:
    gone = decide(ACTIVE, activated=True, seal_error="missing", cluster_hash=OLD)
    written: list[Transition] = []
    previous: Decision | None = Decision(State.ACTIVE, (), cluster_hash=OLD)
    for _ in range(3):
        written += transitions(previous, gone, installation_id=ID, activated_cluster_hash=OLD)
        previous = gone
    assert written == [Transition("licensing.keystore_missing", {"installation_id": ID})]


def test_screens_update_only_when_state_or_reasons_move() -> None:
    a = Decision(State.ACTIVE, ())
    assert changed(None, a)
    assert not changed(a, Decision(State.ACTIVE, (), cluster_hash=NEW))
    assert changed(a, Decision(State.ACTIVE, ("keystore_unverified",)))
    assert changed(a, Decision(State.READ_ONLY, ("cluster_changed",)))


def test_a_key_that_is_not_the_recorded_one_is_read_only_and_audited_once() -> None:
    """Lane C's #870 condition: the keystore's key against the record's public key."""
    swapped = decide(ACTIVE, activated=True, seal_error=None, cluster_hash=OLD, key_matches=False)
    assert (swapped.state, swapped.reasons, swapped.writable) == (
        State.READ_ONLY,
        ("key_mismatch",),
        False,
    )
    first = transitions(
        Decision(State.ACTIVE, (), cluster_hash=OLD),
        swapped,
        installation_id=ID,
        activated_cluster_hash=OLD,
    )
    assert first == [Transition("licensing.key_mismatch", {"installation_id": ID})]
    assert transitions(swapped, swapped, installation_id=ID, activated_cluster_hash=OLD) == []


def test_an_unread_key_is_not_a_mismatch() -> None:
    unread = decide(ACTIVE, activated=True, seal_error=None, cluster_hash=OLD, key_matches=None)
    assert unread.state is State.ACTIVE
    matching = decide(ACTIVE, activated=True, seal_error=None, cluster_hash=OLD, key_matches=True)
    assert matching.state is State.ACTIVE
    before = decide(ACTIVE, activated=False, seal_error=None, cluster_hash=OLD, key_matches=False)
    assert before.state is State.ACTIVE  # nothing recorded yet to compare with


def test_cluster_changed_without_both_hashes_is_an_error_never_a_silent_skip() -> None:
    """Lane C's note 2 on #882: the audit entry needs both hashes; the core guarantees them."""
    import pytest  # noqa: PLC0415 - only this test raises

    changed_now = Decision(State.READ_ONLY, ("cluster_changed",), cluster_hash=None)
    with pytest.raises(ValueError, match="both hashes"):
        transitions(None, changed_now, installation_id=ID, activated_cluster_hash=OLD)
    with_hash = Decision(State.READ_ONLY, ("cluster_changed",), cluster_hash=NEW)
    with pytest.raises(ValueError, match="both hashes"):
        transitions(None, with_hash, installation_id=ID, activated_cluster_hash=None)
