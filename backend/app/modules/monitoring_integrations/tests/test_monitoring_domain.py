"""The pure rules of reading MonetX (WP-053 S6). No I/O."""

from datetime import UTC, datetime, timedelta

import pytest

from app.modules.monitoring_integrations.domain.monitoring import (
    ENDED_AFTER,
    Breaker,
    DeviceState,
    HealthState,
    UnmappedGroup,
    after_run,
    ci_type_for,
    health_of,
    incident_site,
    site_for,
    unmapped_groups,
)

NOW = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("status", "state"),
    [
        ("up", HealthState.UP),
        ("OK", HealthState.UP),
        ("warning", HealthState.DEGRADED),
        ("critical", HealthState.DOWN),
        ("down", HealthState.DOWN),
        ("something new", HealthState.UNKNOWN),
        (None, HealthState.UNKNOWN),
    ],
)
def test_monetx_status_words_map_to_five_codes(status: object, state: HealthState) -> None:
    assert health_of(status) is state


def test_the_breaker_opens_at_its_threshold_and_closes_after_the_cool_down() -> None:
    breaker = Breaker(threshold=3, cool_down=timedelta(seconds=60))
    for _ in range(2):
        breaker = breaker.failed(NOW)
        assert not breaker.is_open(NOW)
    breaker = breaker.failed(NOW)
    assert breaker.is_open(NOW)
    assert breaker.is_open(NOW + timedelta(seconds=59))
    assert not breaker.is_open(NOW + timedelta(seconds=60))  # half-open: one try again
    assert not breaker.succeeded().is_open(NOW)
    assert breaker.succeeded().failures == 0


def test_a_device_is_stale_after_one_missed_run_and_ended_after_three() -> None:
    state, missed = DeviceState.SEEN, 0
    for run in range(1, ENDED_AFTER + 2):
        found = after_run(seen=False, missed_runs=missed, state=state)
        state, missed = found.state, found.missed_runs
        if run < ENDED_AFTER:
            assert (state, found.retire) == (DeviceState.STALE, False)
        elif run == ENDED_AFTER:
            assert (state, found.retire) == (DeviceState.ENDED, True)  # retired once
        else:
            assert (state, found.retire) == (DeviceState.ENDED, False)  # never twice
    back = after_run(seen=True, missed_runs=missed, state=state)
    assert (back.state, back.missed_runs, back.retire) == (DeviceState.SEEN, 0, False)


def test_the_site_map_maps_a_group_or_nothing() -> None:
    site_map = {"DC-1": "a0000000-0000-7000-8000-000000000001", "empty": ""}
    assert site_for(site_map, "DC-1") == "a0000000-0000-7000-8000-000000000001"
    assert site_for(site_map, "DC-2") is None
    assert site_for(site_map, "empty") is None
    assert site_for(site_map, None) is None


def test_device_kinds_become_built_in_ci_types() -> None:
    assert ci_type_for("Router") == "network_device"
    assert ci_type_for("vm") == "server"
    assert ci_type_for("printer") == "hardware"


SITE_A = "a0000000-0000-7000-8000-00000000000a"
SITE_B = "a0000000-0000-7000-8000-00000000000b"
DEFAULT = "a0000000-0000-7000-8000-0000000000df"


def test_the_incident_site_takes_the_devices_groups_first() -> None:
    site_map = {"dc-a": SITE_A, "dc-b": SITE_B}
    assert incident_site(site_map, ["dc-a"], ["dc-b"], DEFAULT) == SITE_A
    # The first mapped device group wins; an unmapped one is skipped.
    assert incident_site(site_map, ["lab", "dc-b", "dc-a"], [], DEFAULT) == SITE_B


def test_the_incident_site_falls_back_to_the_problems_groups_then_the_default() -> None:
    site_map = {"dc-a": SITE_A, "dc-b": SITE_B}
    assert incident_site(site_map, ["lab"], ["other", "dc-b"], DEFAULT) == SITE_B
    assert incident_site(site_map, ["lab"], ["other"], DEFAULT) == DEFAULT
    assert incident_site(site_map, [], [], DEFAULT) == DEFAULT


def test_the_incident_site_is_none_without_a_match_or_a_default() -> None:
    assert incident_site({"dc-a": SITE_A}, ["lab"], ["other"], None) is None
    assert incident_site({}, [], [], None) is None


def test_unmapped_groups_leave_out_mapped_ones_and_sort_by_count() -> None:
    found = unmapped_groups(
        {"dc-a": SITE_A},
        {"dc-a": 9, "lab": 1, "edge": 2, " ": 4},
        {"edge": 1, "core": 5},
    )
    assert found == [
        UnmappedGroup("core", 0, 5),
        UnmappedGroup("edge", 2, 1),
        UnmappedGroup("lab", 1, 0),
    ]


def test_unmapped_groups_are_capped() -> None:
    devices = {f"g{i:03}": 1 for i in range(250)}
    found = unmapped_groups({}, devices, {}, limit=200)
    assert len(found) == 200
    assert found[0].name == "g000"
