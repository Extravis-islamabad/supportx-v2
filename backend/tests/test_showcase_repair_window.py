"""The showcase dates repair: a row written later in its record's request (CI flake, #898).

Every row one request writes shares its created_at (the transaction's now()), while each id is
made when the request reaches that row. On a loaded server an SLA row's id came more than 2 s
after its incident's, and the repair refused a certain repair. No DB and no clock here.
"""

import uuid
from datetime import UTC, datetime, timedelta

from tooling.repair_showcase_dates import REQUEST_WINDOW, TOLERANCE, Plan, id_time_fit

BACK = datetime(2026, 11, 9, 10, 0, tzinfo=UTC)


def test_a_row_within_the_tolerance_is_exact_wherever_it_was_written() -> None:
    for same_request in (True, False):
        assert id_time_fit(BACK, BACK + TOLERANCE, same_request=same_request) == "exact"


def test_a_row_later_in_the_same_request_fits_the_window() -> None:
    assert id_time_fit(BACK, BACK + timedelta(seconds=10), same_request=True) == "window"
    assert id_time_fit(BACK, BACK + REQUEST_WINDOW, same_request=True) == "window"


def test_a_row_from_another_request_is_still_refused() -> None:
    assert id_time_fit(BACK, BACK + timedelta(seconds=10), same_request=False) is None


def test_an_id_earlier_than_the_restored_time_is_refused() -> None:
    earlier = BACK - TOLERANCE - timedelta(seconds=1)
    assert id_time_fit(BACK, earlier, same_request=True) is None


def test_a_row_beyond_a_requests_length_is_refused() -> None:
    far = BACK + REQUEST_WINDOW + timedelta(seconds=1)
    assert id_time_fit(BACK, far, same_request=True) is None


def test_the_boundaries_exactly() -> None:
    """Lane C: 2 s is exact, 120 s is in the window, 120 s and a microsecond is not."""
    tick = timedelta(microseconds=1)
    assert id_time_fit(BACK, BACK + TOLERANCE, same_request=False) == "exact"
    assert id_time_fit(BACK, BACK + TOLERANCE + tick, same_request=False) is None
    assert id_time_fit(BACK, BACK + REQUEST_WINDOW, same_request=True) == "window"
    assert id_time_fit(BACK, BACK + REQUEST_WINDOW + tick, same_request=True) is None
    assert id_time_fit(BACK, BACK - TOLERANCE - tick, same_request=True) is None


def test_the_dry_run_line_shows_the_window_evidence_applied_or_skipped() -> None:
    plan = Plan(uuid.uuid4(), "INC-1", "incident", BACK)
    plan.restored, plan.delta = BACK, timedelta(days=30)
    plan.evidence.append("sla_applications row x written later in the record's request")
    assert "written later in the record's request" in plan.line()
    plan.skip = "something else"
    assert "written later in the record's request" in plan.line()
