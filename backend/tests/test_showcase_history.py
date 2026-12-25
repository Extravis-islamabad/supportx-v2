"""The showcase history's plan (coordinator, 2026-12-24): its spread, its keys. Pure, no I/O."""

from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.modules.work_items.domain import surveys
from tooling import showcase_history as history
from tooling import showcase_lane_a as lane_a
from tooling import showcase_seed as seed

NOW = datetime(2026, 12, 24, 10, 0, tzinfo=UTC)


def test_twelve_months_before_this_one_oldest_first() -> None:
    plans = history.plan(NOW)
    months = sorted({p.month for p in plans})
    assert months == [f"2025-{m:02d}" for m in range(12, 13)] + [
        f"2026-{m:02d}" for m in range(1, 12)
    ]
    assert all(p.start < datetime(2026, 12, 1, tzinfo=UTC) for p in plans)
    assert all(p.start.strftime("%Y-%m") == p.month for p in plans)


def test_the_volumes_the_coordinator_asked_for() -> None:
    kinds = Counter(p.kind for p in history.plan(NOW))
    assert 800 <= kinds["incident"] <= 950  # ~900 over a year
    assert 280 <= kinds["request"] <= 380  # ~30 a month
    assert kinds["change"] == 96  # ~100
    newest = Counter(p.kind for p in history.plan(NOW) if p.month == "2026-11")
    oldest = Counter(p.kind for p in history.plan(NOW) if p.month == "2025-12")
    assert newest["incident"] > oldest["incident"]  # a trend, not a flat line


def test_priorities_breaches_and_majors_are_spread_as_asked() -> None:
    incidents = [p for p in history.plan(NOW) if p.kind == "incident"]
    share = Counter(p.priority for p in incidents)
    total = len(incidents)
    assert 0.03 <= share["p1"] / total <= 0.08
    assert 0.11 <= share["p2"] / total <= 0.19
    breaches = sum(p.breach for p in incidents) / total
    assert 0.05 <= breaches <= 0.10
    majors = [p for p in incidents if p.major]
    assert 2 <= len(majors) <= 4  # a handful
    assert all(p.priority == "p1" for p in majors)
    for p in incidents:  # urgency and impact give the planned priority by the matrix
        assert (p.urgency, p.impact) in history.PRIORITY_INPUTS[p.priority]
        low, high = (history.PAST_HOURS if p.breach else history.WITHIN_HOURS)[p.priority]
        assert low <= p.hours <= high


def test_changes_include_a_few_failed_or_backed_out() -> None:
    outcomes = Counter(p.outcome for p in history.plan(NOW) if p.kind == "change")
    assert 1 <= outcomes["failed"] + outcomes["backed_out"] <= 10
    assert outcomes["successful"] > 70


def test_the_plan_is_stable_so_a_rerun_makes_nothing() -> None:
    later_same_month = datetime(2026, 12, 30, 23, 0, tzinfo=UTC)
    assert history.plan(NOW) == history.plan(later_same_month)
    keys = [p.key for p in history.plan(NOW)]
    assert len(keys) == len(set(keys))


def test_work_happens_on_the_banks_working_days_and_hours() -> None:
    for p in history.plan(NOW, months=2):
        assert p.start.weekday() not in (4, 5)
        assert 8 <= p.start.hour < 16


def test_no_history_subject_is_one_step_seven_picks_as_the_base_seeds() -> None:
    """Freshen picks the base seed's records by subject: a history record is never one."""
    base = {s for s, *_ in seed.SUBJECTS} | set(lane_a.BOARD_SUBJECTS)
    base |= {s for s, *_ in (*lane_a.REQUESTS, *lane_a.LOCAL_REQUESTS)} | lane_a.FIRST_SUBJECTS
    ours = {s for s, _ in history.INCIDENT_SUBJECTS} | set(history.REQUEST_SUBJECTS)
    assert not ours & base


@pytest.mark.parametrize("months", [0, history.MONTHS_MAX + 1])
def test_months_are_bounded(months: int) -> None:
    with pytest.raises(ValueError, match="history months"):
        history.plan(NOW, months)


def test_the_months_setting_defaults_to_twelve_and_is_bounded() -> None:
    assert seed.history_months({}) == history.MONTHS_DEFAULT
    assert seed.history_months({seed.HISTORY_MONTHS_ENV: " 6 "}) == 6
    for bad in ("0", "25", "six", "-3", "1.5"):
        with pytest.raises(seed.SeedError, match=seed.HISTORY_MONTHS_ENV):
            seed.history_months({seed.HISTORY_MONTHS_ENV: bad})


def test_the_bank_tenant_never_runs_the_history_step() -> None:
    """Coordinator, 12-24: the showcase only."""
    assert seed.Step.HISTORY in seed.SHOWCASE.steps
    assert seed.Step.HISTORY not in seed.BANK.steps


def test_the_run_notes_are_appended_never_rewritten(tmp_path: Path) -> None:
    """Haider, 12-25: every record the history makes is logged, so it can be found later."""
    notes = tmp_path / "records.tsv"
    first = datetime(2026, 12, 25, 9, 0, tzinfo=UTC)
    seed.write_run_notes(notes, ["INC-1\tincident\t2026-11\tkey-1\tid-1"], first)
    seed.write_run_notes(notes, ["SR-2\trequest\t2026-11\tkey-2\tid-2"], first.replace(hour=10))
    lines = notes.read_text(encoding="utf-8").splitlines()
    assert lines == [
        seed.RUN_NOTES_HEADER,
        "# run 2026-12-25T09:00:00+00:00",
        "INC-1\tincident\t2026-11\tkey-1\tid-1",
        "# run 2026-12-25T10:00:00+00:00",
        "SR-2\trequest\t2026-11\tkey-2\tid-2",
    ]


def test_the_satisfaction_survey_passes_the_products_own_publish_checks() -> None:
    """What the seed publishes is checked by the same rules the survey screen uses."""
    assert surveys.problems(history.csat_definition()) == []


def test_ratings_are_fixed_per_record_and_lower_when_it_breached() -> None:
    import uuid  # noqa: PLC0415 - only this test needs it

    ids = [uuid.UUID(int=n * 7919) for n in range(2000)]
    levels = [code for code, _ in history.CSAT_SCALE]

    def mean(breached: bool) -> float:
        return sum(levels.index(history.rating_for(i, breached=breached)) for i in ids) / len(ids)

    assert history.rating_for(ids[3], breached=False) == history.rating_for(ids[3], breached=False)
    assert mean(breached=False) < 1.0 < mean(breached=True)  # 0 = very satisfied


def test_every_outcome_but_a_clean_success_says_what_went_wrong() -> None:
    """REQ-REL-028 AC1: a failed outcome is refused without its issues (the 12-month dry run)."""
    outcomes = {p.outcome for p in history.plan(NOW) if p.kind == "change"}
    assert outcomes - {"successful"} <= set(history.ISSUES)


# The showcase's resolution targets in working hours: its named policy for P1 and P2 (4 hours),
# the default policy's 3 and 5 business days for P3 and P4 (9-hour days), and the network group's
# own 8 hours (a P3 or P4 there). A breach must pass the longest one that could apply.
TARGET_WORKING_HOURS = {"p1": 4.0, "p2": 4.0, "p3": 3 * 9.0, "p4": 5 * 9.0}
WEEKS = {  # (working weekdays, start hour, end hour): app/modules/sla/domain/setup.py's presets
    "mon_fri": ((0, 1, 2, 3, 4), 9, 18),
    "sun_thu": ((6, 0, 1, 2, 3), 8, 17),
}


def _working_hours(start: datetime, hours: float, week: str, offset: int) -> float:
    """Working hours between start and start + hours on a week, in a zone `offset` hours east."""
    days, begin, end = WEEKS[week]
    step = timedelta(minutes=15)
    moment, stop, found = (
        start + timedelta(hours=offset),
        start + timedelta(hours=offset + hours),
        0.0,
    )
    while moment < stop:
        if moment.weekday() in days and begin <= moment.hour < end:
            found += 0.25
        moment += step
    return found


def test_every_planned_breach_misses_its_target_in_working_time() -> None:
    """The 12-month dry run breached 39 of 79 planned: elapsed hours fit inside working targets.

    Every planned breach must pass its priority's target on either working week, in UTC and the
    sites' zones (Dubai +4, Islamabad +5), and still be resolved before now.
    """
    breaches = [p for p in history.plan(NOW) if p.kind == "incident" and p.breach]
    assert len(breaches) > 40
    for p in breaches:
        assert p.start + timedelta(hours=p.hours) < NOW
        for week in WEEKS:
            for offset in (0, 4, 5):
                worked = _working_hours(p.start, p.hours, week, offset)
                assert worked > TARGET_WORKING_HOURS[p.priority], (p.key, week, offset, worked)


def test_every_record_gets_a_real_category_and_every_change_a_group() -> None:
    """VMQA-56: "Open by category" and "Success rate by group" showed only "Not set"."""
    from app.modules.work_items.domain.types import DEFAULT_CATEGORIES  # noqa: PLC0415

    leaves = {leaf for children in DEFAULT_CATEGORIES.values() for leaf in children}
    for subject, group, *_ in (*seed.SUBJECTS, *history.INCIDENT_SUBJECTS):
        assert history.category_code(subject, group) in leaves, subject
    groups = {name for _, name, *_ in seed.SUBJECTS}
    assert set(history.CHANGE_GROUPS) == set(history.CHANGE_SUBJECTS)
    assert set(history.CHANGE_GROUPS.values()) <= groups


def test_known_id_sends_only_what_the_tenant_has() -> None:
    assert history.known_id("group_id", {"Service desk": "g1"}, "Service desk") == {
        "group_id": "g1"
    }
    assert history.known_id("group_id", {"Service desk": "g1"}, "Elsewhere") == {}
    assert history.known_id("category_id", {"vpn": "c1"}, None) == {}


def test_a_month_plans_the_same_records_whichever_day_the_seed_runs() -> None:
    """Lane B's #1086 review: pass 2 finds the last run's records by their planned starts."""
    december = history.plan(datetime(2026, 12, 24, 10, 0, tzinfo=UTC))
    february = history.plan(datetime(2027, 2, 3, 9, 0, tzinfo=UTC))
    shared = {"2026-02", "2026-06", "2026-11"}  # in both windows, at different places

    def by_month(plans: list[history.Planned]) -> set[tuple[object, ...]]:
        return {(p.key, p.subject, p.start) for p in plans if p.month in shared}

    assert by_month(december) == by_month(february)
    assert by_month(december)  # the months are there at all
