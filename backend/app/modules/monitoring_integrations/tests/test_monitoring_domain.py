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
    assert back.restore  # seen again after it ended: the same record comes back


def test_a_link_missed_one_two_three_times_then_back(  # REQ-CMDB-014 AC1 (lane C, 12-15)
) -> None:
    state, missed = DeviceState.SEEN, 0
    seen = []
    for _ in range(ENDED_AFTER):
        found = after_run(seen=False, missed_runs=missed, state=state)
        state, missed = found.state, found.missed_runs
        seen.append((state, missed))
    assert seen == [(DeviceState.STALE, 1), (DeviceState.STALE, 2), (DeviceState.ENDED, 3)]
    back = after_run(seen=True, missed_runs=missed, state=state)
    assert (back.state, back.missed_runs, back.restore) == (DeviceState.SEEN, 0, True)


def test_a_blip_shorter_than_three_runs_never_ends_and_resets() -> None:
    first = after_run(seen=False, missed_runs=0, state=DeviceState.SEEN)
    second = after_run(seen=False, missed_runs=first.missed_runs, state=first.state)
    back = after_run(seen=True, missed_runs=second.missed_runs, state=second.state)
    assert (back.state, back.missed_runs, back.restore) == (DeviceState.SEEN, 0, False)
    again = after_run(seen=False, missed_runs=back.missed_runs, state=back.state)
    assert (again.state, again.missed_runs) == (DeviceState.STALE, 1)  # counted from zero


def test_a_device_and_a_link_missing_in_the_same_run_count_independently() -> None:
    device = after_run(seen=False, missed_runs=2, state=DeviceState.STALE)  # its third miss
    link = after_run(seen=False, missed_runs=0, state=DeviceState.SEEN)  # its first
    assert (device.state, device.missed_runs) == (DeviceState.ENDED, 3)
    assert (link.state, link.missed_runs) == (DeviceState.STALE, 1)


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


# --- the admin's kind maps (REQ-CMDB-013, 0252) ---------------------------------------------------


def test_an_empty_device_map_is_the_built_in_one() -> None:
    from app.modules.monitoring_integrations.domain.monitoring import (  # noqa: PLC0415 - local
        BUILT_IN_DEVICE_KINDS,
        ci_type_for,
    )

    for kind, ci_type in BUILT_IN_DEVICE_KINDS.items():
        assert ci_type_for(kind, {}) == ci_type == ci_type_for(kind)
    assert ci_type_for("printer", {}) == "hardware"
    assert ci_type_for(" Router ", {"router": "router_ci"}) == "router_ci"  # the admin's wins
    assert ci_type_for("switch", {"router": "router_ci"}) == "network_device"  # others built in


def test_a_link_with_no_kind_or_an_unknown_kind_is_a_network_link() -> None:
    from app.modules.monitoring_integrations.domain.monitoring import (  # noqa: PLC0415 - local
        relationship_type_for,
    )

    mapped = {"uplink": "depends_on"}
    assert relationship_type_for(mapped, None) == "network_link"  # MonetX sent no kind
    assert relationship_type_for(mapped, "lacp") == "network_link"  # a kind nobody mapped
    assert relationship_type_for(mapped, "UPLINK") == "depends_on"
    assert relationship_type_for({}, "uplink") == "network_link"


def test_a_kind_map_is_checked_before_it_is_saved() -> None:
    from app.modules.monitoring_integrations.domain.monitoring import (  # noqa: PLC0415 - local
        kind_map_problems,
    )

    allowed = frozenset({"server", "network_device"})
    assert kind_map_problems({"router": "network_device"}, allowed) == []
    assert kind_map_problems([], allowed) == ["monitoring_kind_map_invalid"]
    assert kind_map_problems({"Router": "server"}, allowed) == ["monitoring_kind_not_lowercase"]
    assert kind_map_problems({"router": "toaster"}, allowed) == ["monitoring_kind_target_unknown"]
    assert kind_map_problems({"": "server"}, allowed) == ["monitoring_kind_invalid"]
    many = {f"k{i}": "server" for i in range(101)}
    assert kind_map_problems(many, allowed) == ["monitoring_kind_map_too_large"]
