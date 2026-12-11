"""Anti-rollback (WP-013 S2b-3; lane C's blocking condition 1)."""

from datetime import date

import pytest

from app.modules.licensing.domain.licence_order import LicenceStamp, Order, compare, rolled_back

A = LicenceStamp(date(2026, 12, 10), "LIC-POC-2026-001", "a" * 64)
B = LicenceStamp(date(2027, 1, 5), "LIC-2027-00418", "b" * 64)


def test_a_first_licence_is_accepted() -> None:
    assert compare(None, A) is Order.NEWER


def test_a_later_licence_is_accepted_and_an_earlier_one_refused() -> None:
    assert compare(A, B) is Order.NEWER
    assert compare(B, A) is Order.OLDER  # upload B, then the older A: refused


def test_the_same_licence_again_is_a_no_op() -> None:
    assert compare(B, LicenceStamp(B.issued, B.licence_id, B.sha256)) is Order.SAME


def test_the_same_day_needs_a_signed_supersedes() -> None:
    same_day = LicenceStamp(A.issued, "LIC-POC-2026-002", "c" * 64)
    assert compare(A, same_day) is Order.SAME_DATE
    marked = LicenceStamp(A.issued, "LIC-POC-2026-002", "c" * 64, supersedes=A.licence_id)
    assert compare(A, marked) is Order.NEWER
    wrong = LicenceStamp(A.issued, "LIC-POC-2026-002", "c" * 64, supersedes="LIC-OTHER")
    assert compare(A, wrong) is Order.SAME_DATE


def test_licence_ids_are_never_an_order() -> None:
    """'LIC-POC…' sorts after 'LIC-2027…' by letters, but only the dates decide."""
    assert A.licence_id > B.licence_id  # by letters A sorts after B, though B is newer
    assert compare(B, A) is Order.OLDER


def test_a_restore_to_an_older_licence_is_a_rollback() -> None:
    assert rolled_back(B, A)
    assert not rolled_back(A, B)
    assert not rolled_back(B, B)
    assert not rolled_back(None, A)


def test_the_stamp_round_trips_through_the_seal_text() -> None:
    assert LicenceStamp.parse(B.text()) == B


@pytest.mark.parametrize(
    "text",
    ["", "2027-01-05|LIC|short", "not-a-date|LIC|" + "b" * 64, "a|b", "2027-01-05||" + "b" * 64],
)
def test_a_bad_stamp_text_is_none(text: str) -> None:
    assert LicenceStamp.parse(text) is None
