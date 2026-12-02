"""MonetX problems into incidents: the pure rules (WP-053 S7a; ADR-017: MonetX decides). No I/O.

SupportX does no correlation and no monitoring: a problem is whatever MonetX calls one. These rules
only decide, by the tenant's policy, whether a problem makes an incident, at what priority and
with which CIs, and how a later version or a recovery is handled.

- **Closed lists:** problem kinds and severities (labelled, `monitoring.problem_kind.<code>` and
  `monitoring.severity.<code>`). An unknown kind reads `other`; an unknown severity is refused.
- **Idempotent by version:** one problem (connection, external ID) is handled once per version; an
  equal or older version changes nothing.
- **Decisions are codes** (`monitoring.problem_decision.<code>`), kept on the problem row, so an
  admin sees why a problem made no incident. Never MonetX's own text.
"""

import uuid
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any


class ProblemKind(StrEnum):
    """What kind of problem (MonetX's category, mapped per policy; `other` when unknown)."""

    AVAILABILITY = "availability"
    PERFORMANCE = "performance"
    CAPACITY = "capacity"
    CONNECTIVITY = "connectivity"
    HARDWARE = "hardware"
    SECURITY = "security"
    OTHER = "other"


class Severity(StrEnum):
    """How bad, most severe first (`RANK`)."""

    CRITICAL = "critical"
    MAJOR = "major"
    MINOR = "minor"
    WARNING = "warning"


RANK: Mapping[Severity, int] = {
    Severity.CRITICAL: 4,
    Severity.MAJOR: 3,
    Severity.MINOR: 2,
    Severity.WARNING: 1,
}


class ProblemState(StrEnum):
    """Where MonetX says the problem is."""

    OPEN = "open"
    UPDATED = "updated"
    RECOVERED = "recovered"


class Decision(StrEnum):
    """What SupportX did with one version of a problem (a code, labelled)."""

    CREATED = "created"  # an incident was made
    UPDATED = "updated"  # the incident took the newer version
    NOTED = "noted"  # recovered: a note (or kept open by the closure rules)
    RESOLVED = "resolved"  # recovered and untouched: resolved
    IGNORED_SEVERITY = "ignored_severity"  # below the policy's minimum severity
    IGNORED_KIND = "ignored_kind"  # a kind the policy doesn't take
    IGNORED_GROUP = "ignored_group"  # none of its devices is in the policy's groups
    IGNORED_CI_TYPE = "ignored_ci_type"  # none of its CIs is of the policy's types
    NO_POLICY = "no_policy"  # no enabled policy on the connection
    STALE_VERSION = "stale_version"  # an equal or older version: nothing to do
    CLOSED_NOOP = "closed_noop"  # the incident is resolved or closed: never reopened
    RECORD_DELETED = "record_deleted"  # the incident was deleted: never re-created
    RECOVERED_UNSEEN = "recovered_unseen"  # recovered before it ever made an incident
    REFUSED = "refused"  # the entry point refused (the code is kept beside it)


# The note codes the entry point adds (lane A's closed set).
NOTE_UNMAPPED_DEVICE = "unmapped_device"

# Severity to a work item priority code, unless the policy says otherwise.
DEFAULT_PRIORITIES: Mapping[Severity, str] = {
    Severity.CRITICAL: "p1",
    Severity.MAJOR: "p2",
    Severity.MINOR: "p3",
    Severity.WARNING: "p4",
}

# What the connection's service account must hold (lane A's #647 notes, final 2026-11-30).
REQUIRED_RIGHTS: tuple[str, ...] = (
    "incidents.create",
    "incidents.view",
    "incidents.edit",
    "incidents.assign",
    "incidents.change_priority",
    "incidents.resolve",
    "cmdb.view",
)

EXTERNAL_ID_MAX = 200
DEVICES_MAX = 50  # devices kept per problem (IDs only)
CATEGORY_MAX = 60
TITLE_MAX = 1000  # what is passed on to the entry point, which sanitises and caps it again
CATCH_UP_DAYS = 7  # how far back a cursor catch-up may ever read
SIMULATE_MAX = 500  # stored problems replayed by a simulation


class ProblemInvalid(ValueError):
    """A delivered problem that can't be read (a code, never the payload)."""

    def __init__(self, field_name: str) -> None:
        super().__init__(field_name)
        self.field = field_name


@dataclass(frozen=True, slots=True)
class Problem:
    """One version of a MonetX problem, as SupportX reads it.

    `title` is MonetX's own free text: passed to the incident's subject (sanitised there) and
    never stored in this module (no title copy, the S7 plan).
    """

    external_id: str
    version: int
    state: ProblemState
    severity: Severity
    category: str | None
    device_ids: tuple[str, ...]
    groups: tuple[str, ...]
    opened_at: datetime | None
    recovered_at: datetime | None
    title: str


def _text(value: object, name: str, limit: int) -> str:
    if not isinstance(value, str | int) or isinstance(value, bool):
        raise ProblemInvalid(name)
    text = str(value).strip()
    if not 0 < len(text) <= limit or not text.isprintable():
        raise ProblemInvalid(name)
    return text


def _when(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        found = datetime.fromisoformat(value)
    except ValueError:
        return None
    return found if found.tzinfo is not None else None


def _strings(value: object, limit: int) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    out = [str(v).strip() for v in value if isinstance(v, str | int) and not isinstance(v, bool)]
    return tuple(dict.fromkeys(v for v in out if 0 < len(v) <= EXTERNAL_ID_MAX))[:limit]


def parse(item: Mapping[str, Any]) -> Problem:
    """One problem from MonetX's JSON (webhook or catch-up), or `ProblemInvalid(field)`."""
    version = item.get("version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 0:
        raise ProblemInvalid("version")  # noqa: EM101 - a field name, not a message
    try:
        state = ProblemState(str(item.get("state")))
    except ValueError:
        raise ProblemInvalid("state") from None  # noqa: EM101 - a field name, not a message
    try:
        severity = Severity(str(item.get("severity")).lower())
    except ValueError:
        raise ProblemInvalid("severity") from None  # noqa: EM101 - a field name, not a message
    category = item.get("category")
    title = item.get("title")
    return Problem(
        external_id=_text(item.get("id"), "id", EXTERNAL_ID_MAX),
        version=version,
        state=state,
        severity=severity,
        category=str(category)[:CATEGORY_MAX] if isinstance(category, str) and category else None,
        device_ids=_strings(item.get("device_ids"), DEVICES_MAX),
        groups=_strings(item.get("groups"), DEVICES_MAX),
        opened_at=_when(item.get("opened_at")),
        recovered_at=_when(item.get("recovered_at")),
        title=str(title)[:TITLE_MAX] if isinstance(title, str) else "",
    )


def is_newer(version: int, last: int | None) -> bool:
    """Only a strictly newer version is handled (an equal or older one is a no-op)."""
    return last is None or version > last


@dataclass(frozen=True, slots=True)
class Policy:
    """A connection's rules (D-194, Release 1's basic scope): codes and IDs only.

    Every problem makes an incident (de-duplicated per connection and MonetX problem). The policy
    says only **how**: the template, the priority for each severity, the support group for each
    MonetX host group (else `fallback_group_id`), and whether recovery resolves an untouched
    incident (**on by default**, D-194; a worked one stays open with a note, D-050).
    """

    priorities: Mapping[Severity, str] = field(default_factory=lambda: dict(DEFAULT_PRIORITIES))
    group_map: Mapping[str, uuid.UUID] = field(default_factory=dict)  # MonetX host group → ours
    fallback_group_id: uuid.UUID | None = None
    template_id: uuid.UUID | None = None
    resolve_on_recovery: bool = True  # D-194: on by default

    def priority_of(self, severity: Severity) -> str:
        """The priority code for a severity (the policy's map, else the default)."""
        return self.priorities.get(severity, DEFAULT_PRIORITIES[severity])

    def group_of(self, host_groups: Sequence[str]) -> uuid.UUID | None:
        """The support group of the first host group the map names, else the fallback."""
        for group in host_groups:
            found = self.group_map.get(group)
            if found is not None:
                return found
        return self.fallback_group_id


def kind_of(problem: Problem) -> ProblemKind:
    """The problem's kind, for the incident's empty-title fallback.

    MonetX's category if it names one of ours, else `other` (D-194's basic scope has no
    per-policy category map).
    """
    if problem.category is None:
        return ProblemKind.OTHER
    try:
        return ProblemKind(problem.category.lower())
    except ValueError:
        return ProblemKind.OTHER


def missing_rights(held: Iterable[str]) -> list[str]:
    """The rights the service account lacks, in a stable order (none: it may run the policy)."""
    have = set(held)
    return [right for right in REQUIRED_RIGHTS if right not in have]


RULE_KEYS = frozenset(
    {"priorities", "group_map", "fallback_group_id", "template_id", "resolve_on_recovery"}
)
GROUP_MAP_MAX = 200
PRIORITY_CODES = frozenset({"p1", "p2", "p3", "p4"})  # work items' Priority (p1 is the highest)


def policy_from(rules: Mapping[str, Any]) -> Policy:
    """A stored policy's rules (already checked on save) as a `Policy`."""
    return Policy(
        priorities={Severity(s): str(p) for s, p in (rules.get("priorities") or {}).items()},
        group_map={str(g): uuid.UUID(str(t)) for g, t in (rules.get("group_map") or {}).items()},
        fallback_group_id=(
            uuid.UUID(str(rules["fallback_group_id"])) if rules.get("fallback_group_id") else None
        ),
        template_id=uuid.UUID(str(rules["template_id"])) if rules.get("template_id") else None,
        resolve_on_recovery=bool(rules.get("resolve_on_recovery", True)),
    )


def _uuid_ok(value: object) -> bool:
    try:
        uuid.UUID(str(value))
    except ValueError:
        return False
    return True


def rule_problems(rules: Mapping[str, Any]) -> list[tuple[str, str]]:
    """(field, code) problems of submitted rules; empty when they may be saved.

    The shape only: that every mapped group is a live support group of the tenant is checked by
    the service (`group_ids`), as is the template.
    """
    found: list[tuple[str, str]] = [(str(k), "not_allowed") for k in rules if k not in RULE_KEYS]
    priorities = rules.get("priorities", {})
    if (
        not isinstance(priorities, Mapping)
        or any(s not in {x.value for x in Severity} for s in priorities)
        or any(p not in PRIORITY_CODES for p in priorities.values())
    ):
        found.append(("priorities", "invalid_value"))
    group_map = rules.get("group_map", {})
    if (
        not isinstance(group_map, Mapping)
        or len(group_map) > GROUP_MAP_MAX
        or any(not isinstance(g, str) or not 0 < len(g) <= EXTERNAL_ID_MAX for g in group_map)
        or not all(_uuid_ok(t) for t in group_map.values())
    ):
        found.append(("group_map", "invalid_value"))
    for key in ("fallback_group_id", "template_id"):
        value = rules.get(key)
        if value is not None and not _uuid_ok(value):
            found.append((key, "invalid_value"))
    if "resolve_on_recovery" in rules and not isinstance(rules["resolve_on_recovery"], bool):
        found.append(("resolve_on_recovery", "invalid_value"))
    return found


def group_ids(rules: Mapping[str, Any]) -> set[uuid.UUID]:
    """Every support group the rules name (the map's and the fallback), for the service's check."""
    named = {uuid.UUID(str(t)) for t in (rules.get("group_map") or {}).values()}
    if rules.get("fallback_group_id"):
        named.add(uuid.UUID(str(rules["fallback_group_id"])))
    return named


# --- dormant (D-194: outside Release 1's basic scope; kept, tested, unreachable) ---------------
# Screening problems by severity, kind, group or CI type, and simulating a policy, were built
# for the full S7a plan and are kept for a later release. Nothing in the API, the handler or the
# schemas reaches them now; `screen` and `simulate` are referenced only by their own unit tests.


@dataclass(frozen=True, slots=True)
class Screen:
    """Dormant: which problems a later policy would take (codes and IDs)."""

    min_severity: Severity = Severity.MAJOR
    kinds: frozenset[ProblemKind] = frozenset()
    groups: frozenset[str] = frozenset()
    ci_type_ids: frozenset[uuid.UUID] = frozenset()


def screen(
    rules: Screen | None, problem: Problem, ci_type_ids: Iterable[uuid.UUID]
) -> Decision | None:
    """Dormant: why a problem would make no incident under a later screening policy, or None."""
    if rules is None:
        return Decision.NO_POLICY
    if RANK[problem.severity] < RANK[rules.min_severity]:
        return Decision.IGNORED_SEVERITY
    if rules.kinds and kind_of(problem) not in rules.kinds:
        return Decision.IGNORED_KIND
    if rules.groups and rules.groups.isdisjoint(problem.groups):
        return Decision.IGNORED_GROUP
    if rules.ci_type_ids and rules.ci_type_ids.isdisjoint(ci_type_ids):
        return Decision.IGNORED_CI_TYPE
    return None


def simulate(
    rules: Screen, problems: Sequence[tuple[Problem, Sequence[uuid.UUID]]]
) -> dict[str, int]:
    """Dormant: counts by decision a later screening policy would give; writes nothing."""
    counts: Counter[str] = Counter()
    for problem, types in problems[:SIMULATE_MAX]:
        why = screen(rules, problem, types)
        counts[(why or Decision.CREATED).value] += 1
    return dict(counts)


def kept(problem: Problem, decision: Decision) -> dict[str, Any]:
    """What the problem row keeps of this version (IDs and codes; never the title)."""
    return {
        "version": problem.version,
        "state": problem.state.value,
        "severity": problem.severity.value,
        "device_ids": list(problem.device_ids),
        "decision": decision.value,
    }


__all__ = [
    "CATCH_UP_DAYS",
    "DEFAULT_PRIORITIES",
    "NOTE_UNMAPPED_DEVICE",
    "RANK",
    "REQUIRED_RIGHTS",
    "SIMULATE_MAX",
    "Decision",
    "Policy",
    "Problem",
    "ProblemInvalid",
    "ProblemKind",
    "ProblemState",
    "Screen",
    "Severity",
    "group_ids",
    "is_newer",
    "kept",
    "kind_of",
    "missing_rights",
    "parse",
    "policy_from",
    "rule_problems",
    "screen",
    "simulate",
]
