"""Import sources' pure rules (WP-065 I1; ADR-059 on ADR-061; DSC-013). No I/O.

A source says where rows come from (a connector), where they go (a target registered with the
shared import core), how they are matched and mapped, and how often it runs. Its runs are the
core's runs (ADR-061 §2): nothing here keeps a second run, row or problem model.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from app.modules.discovery.domain import file_drop, pickup, rest_pull

NAME_MAX = 100  # identity_access's service identity name length: the two stay in step
IDENTITY_PREFIX = "Import: "  # the run-as identity's name (lane B's condition a)
MIN_SCHEDULE_MINUTES = 60  # never more often than hourly (the coordinator, 12-21)
MAX_SCHEDULE_MINUTES = 7 * 24 * 60  # at least weekly when scheduled at all

NAME_REQUIRED = "import_source_name_required"
SCHEDULE_RANGE = "import_source_schedule_range"
CONNECTOR_UNAVAILABLE = "import_connector_unavailable"
IDENTITY_INACTIVE = "import_identity_inactive"
SETTINGS_NOT_ALLOWED = "import_source_settings_not_allowed"
SCOPE_TOO_LARGE = "import_source_scope_too_large"

# A target's scope (ADR-061 §6) is opaque here but never unbounded: it is stored, answered and
# kept in field history, so it stays small and shallow (lane B's #1069 review).
SCOPE_MAX_CHARS = 4096  # as compact JSON
SCOPE_MAX_DEPTH = 4  # {"a": {"b": [..]}} is depth 3


class ConnectorKind(StrEnum):
    """Where a source's rows come from: the core's `source_kind` codes (ADR-061 §2)."""

    FILE_DROP = "file_drop"  # a scheduled CSV/XLSX from an HTTPS address (I2; SFTP waits, 12-24)
    REST = "rest"  # a JSON API pulled through app/shared/egress (I3)
    FOLDER = "folder"  # CSV/XLSX files an operator lets arrive in a server folder (D-248)


# What an admin changes that steers what a run can touch (lane B's I1 condition 2): every
# change to one of these is audited by field name, never by value.
STEERING_FIELDS = (
    "connector",
    "target",
    "mode",
    "match_key",
    "mapping",
    "scope",
    "schedule_minutes",
    "settings",
    "enabled",
)


@dataclass(frozen=True)
class FieldProblem:
    """A field and the labelled reason it is refused."""

    field: str
    code: str


def identity_name(name: str) -> str:
    """The run-as identity's name, shown in history: "Import: <source name>"."""
    return f"{IDENTITY_PREFIX}{name.strip()}"[:NAME_MAX]


def problems(name: str, schedule_minutes: int | None) -> list[FieldProblem]:
    """What is wrong with a source's own fields (the target and mapping are the core's to check)."""
    found: list[FieldProblem] = []
    if not name.strip():
        found.append(FieldProblem("name", NAME_REQUIRED))
    if schedule_minutes is not None and not (
        MIN_SCHEDULE_MINUTES <= schedule_minutes <= MAX_SCHEDULE_MINUTES
    ):
        found.append(FieldProblem("schedule_minutes", SCHEDULE_RANGE))
    return found


def _depth(value: object) -> int:
    if isinstance(value, Mapping):
        return 1 + max((_depth(v) for v in value.values()), default=0)
    if isinstance(value, list):
        return 1 + max((_depth(v) for v in value), default=0)
    return 0


def shape_problems(
    scope: Mapping[str, object], settings: Mapping[str, object], connector: object
) -> list[FieldProblem]:
    """What is wrong with a source's opaque parts (lane B's #1069 and I2 reviews).

    Settings are a closed list of keys with bounded values per connector (a file drop's in
    `file_drop`, a REST pull's in `rest_pull`). A value here
    is stored, answered and kept in field history for good, so a pasted token must never land
    in it: a secret goes through the credential, write-only. Scope is bounded in size and depth.
    """
    found: list[FieldProblem] = []
    rules = {
        ConnectorKind.FILE_DROP: file_drop.problems,
        ConnectorKind.REST: rest_pull.problems,
        ConnectorKind.FOLDER: pickup.problems,
    }
    known = {kind.value for kind in ConnectorKind}
    check = rules.get(ConnectorKind(connector)) if connector in known else None
    if check is not None:
        found += [
            FieldProblem("settings" if p.key == "settings" else f"settings.{p.key}", p.code)
            for p in check(settings)
        ]
    elif settings:
        found.append(FieldProblem("settings", SETTINGS_NOT_ALLOWED))
    compact = json.dumps(scope, separators=(",", ":"), ensure_ascii=False, default=str)
    if len(compact) > SCOPE_MAX_CHARS or _depth(scope) > SCOPE_MAX_DEPTH:
        found.append(FieldProblem("scope", SCOPE_TOO_LARGE))
    return found


def credential_cleared(before: Mapping[str, object], after: Mapping[str, object]) -> bool:
    """Whether an edit clears the stored credential (lane B's I2 condition 1).

    A credential is bound to where it is sent: a new connector, or a file drop's address moved to
    another scheme, host or port, forgets it, so a re-pointed source never sends the old token.
    `before` and `after` hold "connector" and "settings".
    """
    if before.get("connector") != after.get("connector"):
        return True
    old, new = _mapping(before.get("settings")), _mapping(after.get("settings"))
    if after.get("connector") == ConnectorKind.FILE_DROP:
        return file_drop.credential_cleared(old, new)
    if after.get("connector") == ConnectorKind.REST:
        return rest_pull.credential_cleared(old, new)
    return False


def _mapping(value: object) -> Mapping[str, object]:
    return value if isinstance(value, Mapping) else {}


def next_run_at(after: datetime, schedule_minutes: int | None, *, enabled: bool) -> datetime | None:
    """When a source runs next: never when manual-only or paused."""
    if schedule_minutes is None or not enabled:
        return None
    return after + timedelta(minutes=schedule_minutes)


def is_due(next_run: datetime | None, now: datetime) -> bool:
    """A scheduled source whose time has come."""
    return next_run is not None and next_run <= now


def steering_changes(before: Mapping[str, object], after: Mapping[str, object]) -> Sequence[str]:
    """The steering fields an edit changed, by name only (audited without values)."""
    return [name for name in STEERING_FIELDS if before.get(name) != after.get(name)]
