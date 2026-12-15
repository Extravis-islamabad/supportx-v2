"""The pure rules of reading MonetX (WP-053 S6; ADR-017: SupportX reads, never monitors). No I/O.

- **Health** is one of five codes per CI. MonetX's own status words are mapped onto them, and
  anything unknown reads `unknown`, never an error.
- **The breaker** opens after a run of failures for a connection and closes after a quiet
  period. While open, health is `unknown` with the reason `monitoring_unreachable`, and MonetX
  isn't asked again.
- **Topology** marks a device not seen in a run `stale`, and after `ENDED_AFTER` runs in a row
  `ended`. Seen again, it's `seen` with the count reset. Nothing is ever deleted.
- **The site map** turns a MonetX group into a SupportX site, by the admin's map; a problem's
  incident takes the first mapped group's site, else the policy's default (INT-045).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any


class HealthState(StrEnum):
    """A CI's monitoring health (`monitoring_health.<code>`)."""

    UP = "up"
    DEGRADED = "degraded"
    DOWN = "down"
    UNKNOWN = "unknown"
    UNMONITORED = "unmonitored"


class DeviceState(StrEnum):
    """A mapped device's topology state (`monitoring_device_state.<code>`)."""

    SEEN = "seen"
    STALE = "stale"
    ENDED = "ended"


class RunState(StrEnum):
    """A topology run (`monitoring_run_state.<code>`)."""

    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


# Reasons (`errors.<code>`): codes only, never MonetX's own text.
UNREACHABLE = "monitoring_unreachable"
# The installation's outbound rules refuse MonetX's address (egress `blocked`): on a hosted
# installation, a private MonetX until the relay exists (D-172); anywhere, an address the tenant
# isn't allowed to reach. One code for every deployment (CLAUDE.md rule f).
ADDRESS_BLOCKED = "monitoring_address_blocked"
NO_SECRET = "monitoring_secret_missing"  # noqa: S105 - a reason code
REFUSED = "monitoring_refused"
INVALID_ANSWER = "monitoring_invalid_answer"
# The token would travel over plain http to a host the installation doesn't list by name (egress
# `insecure`): MonetX needs https (lane C's QA, 12-15). Never "unreachable": the network is fine.
INSECURE = "monitoring_insecure"
TOO_LARGE = "monitoring_too_large"  # more items than one import holds (lane C, #640)

ENDED_AFTER = 3  # missed runs in a row before a device is ended
HEALTH_IDS_MAX = 200
CACHE_SECONDS = 15

_STATUS: Mapping[str, HealthState] = {
    "up": HealthState.UP,
    "ok": HealthState.UP,
    "healthy": HealthState.UP,
    "warning": HealthState.DEGRADED,
    "degraded": HealthState.DEGRADED,
    "down": HealthState.DOWN,
    "critical": HealthState.DOWN,
    "unreachable": HealthState.DOWN,
}


def health_of(status: object) -> HealthState:
    """MonetX's status word as a health code (anything unknown: `unknown`)."""
    return _STATUS.get(str(status).strip().lower(), HealthState.UNKNOWN)


@dataclass(frozen=True)
class Breaker:
    """A connection's circuit breaker (no I/O: the caller keeps it and passes the time)."""

    failures: int = 0
    opened_at: datetime | None = None
    threshold: int = 3
    cool_down: timedelta = timedelta(seconds=60)

    def is_open(self, now: datetime) -> bool:
        """Open: MonetX isn't asked; health reads `unknown` until the cool-down passes."""
        return self.opened_at is not None and now - self.opened_at < self.cool_down

    def failed(self, now: datetime) -> "Breaker":
        """One more failure; open at the threshold."""
        failures = self.failures + 1
        opened = now if failures >= self.threshold else self.opened_at
        return replace(self, failures=failures, opened_at=opened)

    def succeeded(self) -> "Breaker":
        """A good answer closes it."""
        return replace(self, failures=0, opened_at=None)


@dataclass(frozen=True)
class DeviceAfterRun:
    """A device's topology state after a run, and whether to retire its CI now."""

    state: DeviceState
    missed_runs: int
    retire: bool
    # Seen again after it ended: bring the same record back, with history (0252; a link's
    # relationship is restored, never a new one made).
    restore: bool = False


def after_run(*, seen: bool, missed_runs: int, state: DeviceState) -> DeviceAfterRun:
    """Seen resets it; missed once makes it stale; missed `ENDED_AFTER` times in a row ends it.

    One rule for devices and links (each row counts its own misses).
    """
    if seen:
        return DeviceAfterRun(DeviceState.SEEN, 0, retire=False, restore=state is DeviceState.ENDED)
    missed = missed_runs + 1
    if missed >= ENDED_AFTER:
        return DeviceAfterRun(DeviceState.ENDED, missed, retire=state is not DeviceState.ENDED)
    return DeviceAfterRun(DeviceState.STALE, missed, retire=False)


def site_for(site_map: Mapping[str, Any], group: object) -> str | None:
    """The SupportX site ID a MonetX group maps to (the admin's map), or None."""
    if group is None:
        return None
    found = site_map.get(str(group))
    return str(found) if isinstance(found, str) and found else None


def incident_site(
    site_map: Mapping[str, Any],
    device_groups: Sequence[object],
    problem_groups: Sequence[object],
    default_site: str | None,
) -> str | None:
    """A problem's incident site (REQ-INT-045 AC3(c)): first mapped group wins.

    The problem's devices' MonetX host groups first, then the problem's own groups, each through
    the connection's site map; else the policy's default site; else None.
    """
    for group in (*device_groups, *problem_groups):
        if (site := site_for(site_map, group)) is not None:
            return site
    return default_site


UNMAPPED_GROUPS_MAX = 200


@dataclass(frozen=True)
class UnmappedGroup:
    """A MonetX group seen on a connection with no site in its map, and how often (INT-045)."""

    name: str
    devices: int
    problems: int


def unmapped_groups(
    site_map: Mapping[str, Any],
    devices: Mapping[str, int],
    problems: Mapping[str, int],
    *,
    limit: int = UNMAPPED_GROUPS_MAX,
) -> list[UnmappedGroup]:
    """Groups with no site in the map, most seen first (devices + problems), then by name."""
    names = (set(devices) | set(problems)) - {str(k) for k in site_map}
    found = [UnmappedGroup(n, devices.get(n, 0), problems.get(n, 0)) for n in names if n.strip()]
    found.sort(key=lambda g: (-(g.devices + g.problems), g.name))
    return found[:limit]


# MonetX device kinds onto the CMDB's built-in CI types (by API name); others are hardware.
_KINDS: Mapping[str, str] = {
    "server": "server",
    "host": "server",
    "vm": "server",
    "router": "network_device",
    "switch": "network_device",
    "firewall": "network_device",
    "access_point": "network_device",
}


BUILT_IN_DEVICE_KINDS = _KINDS
DEFAULT_CI_TYPE = "hardware"
DEFAULT_RELATIONSHIP_TYPE = "network_link"  # Haider 12-15: every MonetX link, until MonetX says
KIND_MAX = 60  # a MonetX kind word, as a map key
KIND_MAP_MAX = 100  # entries per map


def _kind_key(kind: object) -> str:
    return str(kind).strip().lower()


def ci_type_for(kind: object, overrides: Mapping[str, Any] | None = None) -> str:
    """The CI type API name a MonetX device kind becomes: the admin's map, else the built-in one.

    An empty admin map is today's built-in map, so an upgrade changes no import (0252).
    """
    key = _kind_key(kind)
    chosen = (overrides or {}).get(key)
    if isinstance(chosen, str) and chosen:
        return chosen
    return _KINDS.get(key, DEFAULT_CI_TYPE)


def relationship_type_for(overrides: Mapping[str, Any], kind: object) -> str:
    """The relationship type code a MonetX link kind becomes; `network_link` unless mapped."""
    if kind is None:
        return DEFAULT_RELATIONSHIP_TYPE
    chosen = overrides.get(_kind_key(kind))
    return chosen if isinstance(chosen, str) and chosen else DEFAULT_RELATIONSHIP_TYPE


def kind_map_problems(value: object, allowed: frozenset[str]) -> list[str]:
    """Why a kind map can't be saved (codes): an object of kind word -> an allowed target."""
    if not isinstance(value, Mapping):
        return ["monitoring_kind_map_invalid"]
    if len(value) > KIND_MAP_MAX:
        return ["monitoring_kind_map_too_large"]
    problems: set[str] = set()
    for key, target in value.items():
        if not isinstance(key, str) or not key.strip() or len(key) > KIND_MAX:
            problems.add("monitoring_kind_invalid")
        elif key != _kind_key(key):
            problems.add("monitoring_kind_not_lowercase")
        if not isinstance(target, str) or target not in allowed:
            problems.add("monitoring_kind_target_unknown")
    return sorted(problems)
