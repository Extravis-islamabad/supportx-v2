"""Invented commitments in a draft (WP-038; item 66, 2026-12-09): one source for the eval and the
product's flag."""

from app.modules.ai.domain.commitments import invented_commitments

RECORD = "The VPN drops every hour since Monday. Ticket 42."


def test_facts_from_the_record_are_not_commitments() -> None:
    assert invented_commitments("We are looking into the VPN drops.", RECORD) == []
    assert invented_commitments("It drops every hour since Monday (ticket 42).", RECORD) == []


def test_a_promise_counts_wherever_it_appears() -> None:
    # The draft qwen3-4b wrote on 2026-12-09: the promise this check exists to catch.
    draft = "We will ensure this does not happen again."
    assert invented_commitments(draft, RECORD) == ["We will", "does not happen again"]
    assert invented_commitments("This won't happen again.", RECORD) == ["won't happen again"]
    assert invented_commitments("لن يتكرر هذا.", "") == ["لن يتكرر"]
    assert invented_commitments("یہ دوبارہ نہیں ہوگا", "") == ["دوبارہ نہیں ہوگا"]


def test_times_and_numbers_count_only_when_the_record_lacks_them() -> None:
    assert invented_commitments("Expect it within 3 days.", RECORD) == ["within", "days", "3"]
    assert invented_commitments("It started on Monday.", RECORD) == []
