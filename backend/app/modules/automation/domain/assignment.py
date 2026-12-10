"""Routing and auto-assignment without I/O (WP-029; REQ-ASG-001..004, 006, 011).

Routing picks the group: the first matching routing rule, else the category's suggested group,
else a group serving the record's site (REQ-ASG-013), else the tenant's fallback group.
Auto-assignment picks a technician **inside the record's group only**, among available members,
by round robin or load balancing. Both say why, so history can
name the rule, the method and (for load balancing) the loads compared.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum

from app.modules.automation.domain.rules import JsonValue, matches

# Load weights per priority (Appendix A): P1 = 4, P2 = 3, P3 = 2, P4 = 1.
LOAD_WEIGHTS: Mapping[str, int] = {"p1": 4, "p2": 3, "p3": 2, "p4": 1}
DEFAULT_WEIGHT = 1


class AssignMethod(StrEnum):
    """How a group spreads its new work (REQ-ASG-002..004)."""

    ROUND_ROBIN = "round_robin"
    LOAD_BALANCING = "load_balancing"


class Availability(StrEnum):
    """A technician's own state (REQ-ASG-006): away people are never auto-assigned."""

    AVAILABLE = "available"
    AWAY = "away"


@dataclass(frozen=True)
class RoutingRuleDef:
    """An enabled routing rule, in order."""

    id: str
    name: str
    conditions: Mapping[str, object] | None
    group_id: str
    overwrite: bool = False
    site_id: str | None = None


@dataclass(frozen=True)
class RoutingChoice:
    """The group to set, and why (for history)."""

    group_id: str
    reason: str  # rule | entry | category | site | fallback
    rule_id: str | None = None
    rule: str | None = None
    # REQ-ASG-013: the record's site, and whether the chosen group serves it (None: no site, or
    # not asked). A category group that does not serve the site is still the category's choice,
    # and the explain line says so (the coordinator, 2026-12-06).
    site_id: str | None = None
    serves_site: bool | None = None


# REQ-ASG-015: what routing and assignment looked at, in order, when a caller asks (a test or
# the explanation stored with an auto-assignment). A save passes no trace and is unchanged.
RULE_MATCHED, RULE_NO_MATCH, RULE_SITE_MISMATCH = "matched", "no_match", "site_mismatch"
RULE_KEPT_GROUP = "kept_group"  # matched, but the record keeps the group a person chose
PICKED, AWAY, AT_CAP = "picked", "away", "at_cap"
NOT_THIS_TURN, HIGHER_LOAD = "not_this_turn", "higher_load"


@dataclass(frozen=True)
class RuleCheck:
    """One routing rule looked at, and what came of it."""

    rule_id: str
    outcome: str


@dataclass(frozen=True)
class CandidateCheck:
    """One group member looked at (IDs and counts only, never a name: the coordinator)."""

    user_id: str
    outcome: str  # picked | away | at_cap | not_this_turn | higher_load
    load: int
    open_count: int


def route(  # noqa: PLR0913 - the rules, the record and each keyword-only fallback by name
    rules: Sequence[RoutingRuleDef],
    record: Mapping[str, JsonValue],
    *,
    category_group: str | None,
    fallback_group: str | None,
    entry_group: str | None = None,
    site_groups: Sequence[str] = (),
    trace: list[RuleCheck] | None = None,
) -> RoutingChoice | None:
    """The group for a record (REQ-ASG-001).

    A group a person chose is kept, unless a matching rule says "overwrite". After the rules,
    the group of the way the record came in (a mailbox, WP-024) comes before the category's.
    `site_groups`: the active groups serving the record's site, first by name (REQ-ASG-013); the
    first is chosen when no rule, entry point or category decides.
    """
    has_group = record.get("group_id") is not None

    def checked(rule: RoutingRuleDef, outcome: str) -> None:
        if trace is not None:
            trace.append(RuleCheck(rule.id, outcome))

    for rule in rules:
        if rule.site_id is not None and record.get("site_id") != rule.site_id:
            checked(rule, RULE_SITE_MISMATCH)
            continue
        if not matches(rule.conditions, None, record):
            checked(rule, RULE_NO_MATCH)
            continue
        if (has_group and not rule.overwrite) or record.get("group_id") == rule.group_id:
            checked(rule, RULE_KEPT_GROUP)
            return None
        checked(rule, RULE_MATCHED)
        return RoutingChoice(rule.group_id, "rule", rule.id, rule.name)
    if has_group:
        return None
    site = record.get("site_id")
    return _after_rules(
        site if isinstance(site, str) else None,
        category_group=category_group,
        fallback_group=fallback_group,
        entry_group=entry_group,
        site_groups=site_groups,
    )


def _after_rules(
    site_id: str | None,
    *,
    category_group: str | None,
    fallback_group: str | None,
    entry_group: str | None,
    site_groups: Sequence[str],
) -> RoutingChoice | None:
    """No rule decided: the entry point's group, the category's, the site's, the fallback."""
    if entry_group is not None:
        return RoutingChoice(entry_group, "entry")
    if category_group is not None:
        serves = None if site_id is None else category_group in site_groups
        return RoutingChoice(category_group, "category", site_id=site_id, serves_site=serves)
    if site_id is not None and site_groups:
        return RoutingChoice(site_groups[0], "site", site_id=site_id, serves_site=True)
    if fallback_group is not None:
        return RoutingChoice(fallback_group, "fallback")
    return None


@dataclass(frozen=True)
class Candidate:
    """A member of the group who may be assigned the record, with what the choice needs."""

    user_id: str
    available: bool
    load: int  # weighted open load (LOAD_WEIGHTS)
    open_count: int  # open records, for the load cap
    last_assigned_at: datetime | None  # by auto-assignment in this group


@dataclass(frozen=True)
class AssignmentChoice:
    """Who gets the record, by which method, with the loads compared (REQ-ASG-004 AC3)."""

    user_id: str | None
    method: AssignMethod
    reason: str  # assigned | nobody_available | all_at_cap | no_members
    loads: dict[str, int] = field(default_factory=dict)


def choose(
    method: AssignMethod,
    candidates: Sequence[Candidate],
    *,
    load_cap: int | None = None,
    trace: list[CandidateCheck] | None = None,
) -> AssignmentChoice:
    """Pick one available member under the cap (REQ-ASG-003, 004, 006, 011).

    Round robin: whoever was auto-assigned least recently (never first). Load balancing: the
    lowest weighted load, ties to whoever was assigned least recently. Nobody: the record stays
    in the group queue, with the reason.
    """
    choice = _choose(method, candidates, load_cap)
    if trace is not None:
        trace.extend(_why(method, candidates, load_cap, choice.user_id))
    return choice


def _why(
    method: AssignMethod,
    candidates: Sequence[Candidate],
    load_cap: int | None,
    picked: str | None,
) -> list[CandidateCheck]:
    """Each member and why they were or were not picked (REQ-ASG-015 AC1), in the given order."""
    found: list[CandidateCheck] = []
    for c in candidates:
        if c.user_id == picked:
            outcome = PICKED
        elif not c.available:
            outcome = AWAY
        elif load_cap is not None and c.open_count >= load_cap:
            outcome = AT_CAP
        elif method == AssignMethod.LOAD_BALANCING:
            outcome = HIGHER_LOAD  # a higher load, or the same with a later turn
        else:
            outcome = NOT_THIS_TURN
        found.append(CandidateCheck(c.user_id, outcome, c.load, c.open_count))
    return found


def _choose(
    method: AssignMethod, candidates: Sequence[Candidate], load_cap: int | None
) -> AssignmentChoice:
    if not candidates:
        return AssignmentChoice(None, method, "no_members")
    available = [c for c in candidates if c.available]
    if not available:
        return AssignmentChoice(None, method, "nobody_available")
    under_cap = [c for c in available if load_cap is None or c.open_count < load_cap]
    if not under_cap:
        return AssignmentChoice(None, method, "all_at_cap")

    def turn(candidate: Candidate) -> tuple[bool, datetime, str]:
        # Never auto-assigned first, then the oldest turn, then a stable order by ID. (Within a
        # group of equal first elements every time is aware, or every one is the sentinel.)
        last = candidate.last_assigned_at
        return (last is not None, last or datetime.min.replace(tzinfo=UTC), candidate.user_id)

    if method == AssignMethod.ROUND_ROBIN:
        chosen = min(under_cap, key=turn)
        return AssignmentChoice(chosen.user_id, method, "assigned")
    loads = {c.user_id: c.load for c in under_cap}
    chosen = min(under_cap, key=lambda c: (c.load, *turn(c)))
    return AssignmentChoice(chosen.user_id, method, "assigned", loads)


def weighted_load(priorities: Sequence[str]) -> int:
    """The load of a technician's open records (REQ-ASG-004)."""
    return sum(LOAD_WEIGHTS.get(priority, DEFAULT_WEIGHT) for priority in priorities)
