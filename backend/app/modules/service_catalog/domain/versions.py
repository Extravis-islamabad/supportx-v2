"""Comparing two versions of a catalogue item (WP-047b S4a; REQ-CAT-025 AC2). Pure, no I/O.

The comparison lists the questions, the approval stages and the fulfilment tasks that were
added, removed or changed between two versions, and the other fields that changed. Questions
and tasks match by their key; stages by their position (a stage has no key of its own).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

# The other fields a comparison names when they differ (words come from the field's label).
# Fields added to items after a version could already be kept, with the value every item had
# before (each column's server default). A version kept earlier has no key: it reads this, the
# value it had then, never today's live value (lane A's #976 note; review_step: 0274).
LATER_DEFAULTS: Mapping[str, Any] = {"review_step": True}


def with_later_defaults(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    """A kept version's fields, with the value it had for any field added after it was kept."""
    return {**LATER_DEFAULTS, **snapshot}


COMPARED_FIELDS = (
    "names",
    "descriptions",
    "category_id",
    "audience",
    "default_priority",
    "sla_policy_id",
    "group_id",
    "technician_id",
    "max_quantity",
    "request_limit",
    "request_limit_days",
    "over_limit",
    "price",
    "price_period",
    "charge_to",
    "form_sections",
    "form_rules",
)


class DiffKind(StrEnum):
    """How a part differs between the two versions."""

    ADDED = "added"
    REMOVED = "removed"
    CHANGED = "changed"


@dataclass(frozen=True)
class PartDiff:
    """One question, stage or task that differs: its key (or stage number) and what changed."""

    key: str
    kind: DiffKind
    # The changed attributes of a changed part (e.g. `label`, `required`); empty otherwise.
    fields: tuple[str, ...] = ()
    # Its name per language from its own version (the newer one, or the older for a removed
    # part), so a screen names it even when the item no longer has it (lane C, #949).
    names: Mapping[str, str] | None = None


@dataclass(frozen=True)
class VersionDiff:
    """What differs from `older` to `newer`."""

    questions: list[PartDiff] = field(default_factory=list)
    stages: list[PartDiff] = field(default_factory=list)
    tasks: list[PartDiff] = field(default_factory=list)
    fields: list[str] = field(default_factory=list)


def _by_key(parts: Sequence[Mapping[str, Any]] | None) -> dict[str, Mapping[str, Any]]:
    return {str(p.get("key")): p for p in parts or [] if p.get("key") is not None}


def _names(part: Mapping[str, Any]) -> Mapping[str, str] | None:
    """A question's label or a task's title, per language."""
    found = part.get("label") or part.get("title")
    return dict(found) if isinstance(found, Mapping) else None


def _changed_attributes(old: Mapping[str, Any], new: Mapping[str, Any]) -> tuple[str, ...]:
    return tuple(sorted(k for k in set(old) | set(new) if old.get(k) != new.get(k)))


def _diff_keyed(
    older: Sequence[Mapping[str, Any]] | None, newer: Sequence[Mapping[str, Any]] | None
) -> list[PartDiff]:
    before, after = _by_key(older), _by_key(newer)
    out: list[PartDiff] = []
    for key, part in after.items():
        if key not in before:
            out.append(PartDiff(key, DiffKind.ADDED, names=_names(part)))
        elif changed := _changed_attributes(before[key], part):
            out.append(PartDiff(key, DiffKind.CHANGED, changed, _names(part)))
    out.extend(
        PartDiff(key, DiffKind.REMOVED, names=_names(part))
        for key, part in before.items()
        if key not in after
    )
    return out


def stages_of(approval: Mapping[str, Any] | None) -> list[Mapping[str, Any]]:
    """An item's approval stages: a list of stages, or the single stage form, or none."""
    if not approval:
        return []
    stages = approval.get("stages")
    if isinstance(stages, list):
        return [s for s in stages if isinstance(s, Mapping)]
    return [approval]


def _diff_stages(
    older: Sequence[Mapping[str, Any]], newer: Sequence[Mapping[str, Any]]
) -> list[PartDiff]:
    out: list[PartDiff] = []
    for at in range(max(len(older), len(newer))):
        number = str(at + 1)
        if at >= len(older):
            out.append(PartDiff(number, DiffKind.ADDED))
        elif at >= len(newer):
            out.append(PartDiff(number, DiffKind.REMOVED))
        elif changed := _changed_attributes(older[at], newer[at]):
            out.append(PartDiff(number, DiffKind.CHANGED, changed))
    return out


def compare(older: Mapping[str, Any], newer: Mapping[str, Any]) -> VersionDiff:
    """What changed from one version's fields to another's (as field history keeps them)."""
    return VersionDiff(
        questions=_diff_keyed(older.get("questions"), newer.get("questions")),
        stages=_diff_stages(stages_of(older.get("approval")), stages_of(newer.get("approval"))),
        tasks=_diff_keyed(older.get("plan"), newer.get("plan")),
        fields=[name for name in COMPARED_FIELDS if older.get(name) != newer.get(name)],
    )
