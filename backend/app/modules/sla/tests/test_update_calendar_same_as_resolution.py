"""D-224: an update target with no calendar of its own takes its resolution target's calendar."""

import uuid

from app.modules.sla.domain.policy import (
    CalendarSource,
    TargetKind,
    TargetRow,
    TargetUnit,
    target_problems,
    targets_for,
)

FIXED = uuid.uuid4()
UPDATE, RESOLUTION = TargetKind.UPDATE, TargetKind.RESOLUTION
HOURS = TargetUnit.HOURS


def _row(
    kind: TargetKind,
    priority: str | None,
    source: CalendarSource | None,
    fixed_calendar_id: uuid.UUID | None = None,
) -> TargetRow:
    return TargetRow(kind, priority, 4, HOURS, source, fixed_calendar_id)


def test_an_update_row_follows_its_prioritys_resolution_calendar() -> None:
    rows = [
        _row(RESOLUTION, "p1", CalendarSource.FIXED, fixed_calendar_id=FIXED),
        _row(RESOLUTION, None, CalendarSource.GROUP),
        _row(UPDATE, None, None),
    ]
    p1 = targets_for(rows, "p1")[UPDATE]
    assert (p1.source, p1.fixed_calendar_id) == (CalendarSource.FIXED, FIXED)
    p3 = targets_for(rows, "p3")[UPDATE]  # no p3 resolution row: the all-priorities one
    assert (p3.source, p3.fixed_calendar_id) == (CalendarSource.GROUP, None)


def test_an_untracked_resolution_still_lends_its_calendar_and_none_means_site() -> None:
    untracked = TargetRow(RESOLUTION, None, None, HOURS, CalendarSource.AROUND_THE_CLOCK)
    assert targets_for([untracked, _row(UPDATE, None, None)], "p2")[UPDATE].source is (
        CalendarSource.AROUND_THE_CLOCK
    )
    assert targets_for([_row(UPDATE, None, None)], "p2")[UPDATE].source is CalendarSource.SITE


def test_an_update_row_with_its_own_calendar_keeps_it() -> None:
    rows = [_row(RESOLUTION, None, CalendarSource.GROUP), _row(UPDATE, None, CalendarSource.SITE)]
    assert targets_for(rows, None)[UPDATE].source is CalendarSource.SITE


def test_only_an_update_row_may_follow_resolution() -> None:
    assert target_problems([_row(RESOLUTION, None, None)]) == [
        (0, "same_as_resolution_update_only")
    ]
    assert target_problems([_row(UPDATE, None, None)]) == []
