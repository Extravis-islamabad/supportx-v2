"""Incident templates and admin pick lists (WP-020c; REQ-INC-035, REQ-INC-007, REQ-INC-093).

Pure domain code, no I/O. A template says which fields the create form shows, which are
required, what they start with, and (for the portal, WP-028) what a requester may see and fill
in. Subject and requester are always shown and required: a record without them cannot exist
(REQ-INC-001 AC1). A configuration that could never work is refused when it is saved
(REQ-WI-009 AC4): a hidden required field without a default value would block every create.

Pick lists (levels, closure codes) hold admin-defined values with translations, an order and a
retire flag (REQ-ADM-043): a retired value is not offered for new input but still labels the
records that use it.
"""

import re
import secrets
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from app.modules.work_items.domain.lifecycle import ReasonList, WorkItemAction

IMPACT_DETAILS_MAX = 2000
TEMPLATE_GROUP_MAX = 60
# A template offered only to these support groups' members (REQ-PRB-021; 0109's cap).
TEMPLATE_GROUPS_MAX = 50
TEMPLATE_DESCRIPTION_MAX = 500
LIST_VALUES_MAX = 100


CONFIRMED_BY_REQUESTER = "confirmed_by_requester"
# Set only by an approval rejection that closes the record (a change's acceptance or CAB, a
# request's approval): never chosen by a person, so every closed record still says why it closed.
# Not "rejected": that is a release's own code, which people choose (REQ-REL-050).
REJECTED_BY_APPROVAL = "approval_rejected"


class PickList(StrEnum):
    """Admin-managed value lists: the reason lists plus levels and closure codes."""

    PAUSE = ReasonList.PAUSE.value
    THIRD_PARTY = ReasonList.THIRD_PARTY.value
    CANCEL = ReasonList.CANCEL.value
    REOPEN = ReasonList.REOPEN.value
    REASSIGN = ReasonList.REASSIGN.value
    LEVEL = "level"
    CLOSURE_CODE = "closure_code"
    # problems (WP-044a, REQ-PRB-005): their type and root cause category, seeded for problems
    PROBLEM_TYPE = "problem_type"
    ROOT_CAUSE = "root_cause"
    # Releases (WP-058a; REQ-REL-003, -005): their own lists, never shared with changes.
    RELEASE_TYPE = "release_type"
    RELEASE_REASON = "release_reason"
    DOWNTIME_KIND = "downtime_kind"  # WP-058a s4 (REQ-REL-027)
    # Changes (WP-045a; REQ-CHG-005, -011): their own lists, never shared with releases.
    CHANGE_TYPE = "change_type"
    CHANGE_REASON = "change_reason"


# The settings a list's values may carry (0093, `work_item_reasons.attributes`).
LIST_ATTRIBUTES: Mapping[PickList, frozenset[str]] = {
    # REQ-REL-003: a release type may set the default template and a default risk.
    PickList.RELEASE_TYPE: frozenset({"default_template_id", "default_risk"}),
}


REASON_LISTS = frozenset(PickList(r.value) for r in ReasonList)

# Appendix A has no levels or closure codes; these defaults are D-083 (WP-020c plan).
# Problems only (Appendix A of 04-problems.md): seeded for the problem type, admin-editable.
PROBLEM_LIST_VALUES: Mapping[PickList, tuple[str, ...]] = {
    PickList.PROBLEM_TYPE: ("reactive", "proactive"),
    PickList.ROOT_CAUSE: (
        "software_defect",
        "configuration_error",
        "hardware_failure",
        "capacity_or_performance",
        "third_party",
        "process_or_procedure",
        "human_error",
        "security",
        "unknown",
    ),
}

DEFAULT_LIST_VALUES: Mapping[PickList, tuple[str, ...]] = {
    PickList.LEVEL: ("tier_1", "tier_2", "tier_3", "tier_4"),
    # "confirmed_by_requester": set when the requester confirms or the record auto-closes, so
    # reports tell technician closure from customer confirmation (D-107, product owner).
    PickList.CLOSURE_CODE: (
        "fixed",
        "workaround",
        "no_fault_found",
        "duplicate",
        "user_error",
        "confirmed_by_requester",
    ),
}

# A release closes with a code of its own kind (REQ-REL-050; 06-releases-projects.md §12):
# never an incident's "fixed" or "workaround".
RELEASE_CLOSURE_CODES: tuple[str, ...] = (
    "completed",
    "completed_with_issues",
    "rolled_back",
    "deferred",
    "rejected",
    "canceled",
)


# A request and a change close with codes of their own kind too (QA P4-15, P5-16): a request
# is fulfilled, not "fixed"; a change succeeds or is backed out.
REQUEST_CLOSURE_CODES: tuple[str, ...] = (
    "fulfilled",
    "partially_fulfilled",
    "not_needed",
    "duplicate",
    "withdrawn",
    # A requester's own confirmation, and auto-close, close with it (resolution.py, D-107).
    "confirmed_by_requester",
    "approval_rejected",  # an approval rejection closes with it (REJECTED_BY_APPROVAL, seed v8)
)
CHANGE_CLOSURE_CODES: tuple[str, ...] = (
    "successful",
    "successful_with_issues",
    "backed_out",
    "failed",
    "withdrawn",
    "approval_rejected",  # an approval rejection closes with it (REJECTED_BY_APPROVAL, seed v8)
)
# The types with closure codes of their own, by type code; every other type has an incident's.
OWN_CLOSURE_CODES: dict[str, tuple[str, ...]] = {
    "release": RELEASE_CLOSURE_CODES,
    "service_request": REQUEST_CLOSURE_CODES,
    "change": CHANGE_CLOSURE_CODES,
}


def closure_codes_for(type_code: str) -> tuple[str, ...]:
    """The closure codes a type is seeded with."""
    return OWN_CLOSURE_CODES.get(type_code, DEFAULT_LIST_VALUES[PickList.CLOSURE_CODE])


# Which reason list a transition asks from when an admin turns its reason prompt on.
ACTION_REASON_LIST: Mapping[WorkItemAction, ReasonList] = {
    WorkItemAction.WAIT_REQUESTER: ReasonList.PAUSE,
    WorkItemAction.WAIT_THIRD_PARTY: ReasonList.THIRD_PARTY,
    WorkItemAction.CANCEL: ReasonList.CANCEL,
    WorkItemAction.REOPEN: ReasonList.REOPEN,
}

_CODE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")


def new_value_code() -> str:
    """A stable code for an admin-added value; the screens show its labels, never the code."""
    return f"v_{secrets.token_hex(5)}"


def is_admin_code(code: str) -> bool:
    """Whether a value was added by an admin (it then must keep a name of its own)."""
    return code.startswith("v_")


def is_code(value: str) -> bool:
    """Lowercase stable code (the same rule as the database check)."""
    return _CODE.fullmatch(value) is not None


# --- templates ------------------------------------------------------------------------------------


class TemplateField(StrEnum):
    """Fields a template configures, in the order the form shows them."""

    SUBJECT = "subject"
    REQUESTER_ID = "requester_id"
    ON_BEHALF_OF_ID = "on_behalf_of_id"
    CHANNEL = "channel"
    SITE_ID = "site_id"
    DEPARTMENT_ID = "department_id"
    CATEGORY_ID = "category_id"
    LEVEL = "level"
    GROUP_ID = "group_id"
    TECHNICIAN_ID = "technician_id"
    IMPACT = "impact"
    URGENCY = "urgency"
    IMPACT_DETAILS = "impact_details"
    DESCRIPTION = "description"
    TAGS = "tags"


# Always shown and required, whatever the template says.
FIXED_FIELDS = frozenset({TemplateField.SUBJECT, TemplateField.REQUESTER_ID})
# Fields a template may give a starting value (people pickers start empty: a default
# technician would assign every incident from the template to one person).
DEFAULTABLE = frozenset(
    {
        TemplateField.SUBJECT,
        TemplateField.CHANNEL,
        TemplateField.SITE_ID,
        TemplateField.DEPARTMENT_ID,
        TemplateField.CATEGORY_ID,
        TemplateField.LEVEL,
        TemplateField.GROUP_ID,
        TemplateField.IMPACT,
        TemplateField.URGENCY,
        TemplateField.IMPACT_DETAILS,
        TemplateField.DESCRIPTION,
        TemplateField.TAGS,
    }
)


@dataclass(frozen=True)
class FieldRule:
    """How a template treats one field."""

    shown: bool = True
    required: bool = False
    requester_can_see: bool = True
    requester_can_fill: bool = False


def default_rules() -> dict[str, FieldRule]:
    """Every field shown; only subject and requester required (the seeded template)."""
    rules = {f.value: FieldRule() for f in TemplateField}
    for fixed in FIXED_FIELDS:
        rules[fixed.value] = FieldRule(required=True, requester_can_fill=True)
    rules[TemplateField.DESCRIPTION.value] = FieldRule(requester_can_fill=True)
    return rules


CUSTOM_PREFIX = "custom."
_CUSTOM = re.compile(r"^custom\.[a-z][a-z0-9_]{1,39}$")


def is_custom(name: str) -> bool:
    """A custom field's name in templates: `custom.<key>` (WP-026)."""
    return _CUSTOM.fullmatch(name) is not None


def _fixed(name: str) -> bool:
    return name in set(TemplateField) and TemplateField(name) in FIXED_FIELDS


def rules_from_json(raw: Mapping[str, Any] | None) -> dict[str, FieldRule]:
    """Stored rules with any field the stored copy lacks filled from the defaults.

    Custom fields (`custom.<key>`) appear only when the template has a rule for them; a custom
    field without one is shown and optional, like a new built-in field.
    """
    rules = default_rules()
    for name, value in (raw or {}).items():
        if (name in rules or is_custom(name)) and isinstance(value, Mapping):
            rules[name] = FieldRule(
                shown=bool(value.get("shown", True)),
                required=bool(value.get("required", False)),
                requester_can_see=bool(value.get("requester_can_see", True)),
                requester_can_fill=bool(value.get("requester_can_fill", False)),
            )
    return rules


def rules_to_json(rules: Mapping[str, FieldRule]) -> dict[str, dict[str, bool]]:
    """For the JSONB column."""
    return {
        name: {
            "shown": r.shown,
            "required": r.required,
            "requester_can_see": r.requester_can_see,
            "requester_can_fill": r.requester_can_fill,
        }
        for name, r in rules.items()
    }


def _empty(value: Any) -> bool:  # noqa: ANN401 - any default value
    return value is None or value in ("", [])


def rule_problems(
    rules: Mapping[str, FieldRule], defaults: Mapping[str, Any]
) -> list[tuple[str, str]]:
    """(field path, problem code) for rules that can never work (REQ-WI-009 AC4)."""
    problems: list[tuple[str, str]] = []
    for name, rule in rules.items():
        if name not in set(TemplateField) and not is_custom(name):
            problems.append((f"fields.{name}", "unknown_field"))
            continue
        if _fixed(name) and not (rule.shown and rule.required):
            problems.append((f"fields.{name}", "field_always_required"))
        elif _fixed(name) and not (rule.requester_can_see and rule.requester_can_fill):
            # A requester could never log anything from the portal without them (D-086).
            problems.append((f"fields.{name}", "requester_always_needed"))
        if rule.required and not rule.shown and _empty(defaults.get(name)):
            # Nobody could ever fill it in: every create would be refused.
            problems.append((f"fields.{name}", "hidden_required_needs_default"))
        if (
            rule.requester_can_fill
            and not rule.requester_can_see
            and not _fixed(name)  # those say "always needed" instead
        ):
            problems.append((f"fields.{name}", "fill_needs_see"))
    problems.extend(
        (f"defaults.{name}", "no_default_allowed")
        for name in defaults
        if not is_custom(name)
        and (name not in set(TemplateField) or TemplateField(name) not in DEFAULTABLE)
    )
    return problems


def missing_required(
    rules: Mapping[str, FieldRule], values: Mapping[str, Any]
) -> list[tuple[str, str]]:
    """Required (non-fixed) fields left empty on a create; the fixed ones are checked anyway."""
    return [
        (name, "required")
        for name, rule in rules.items()
        if rule.required and not _fixed(name) and _empty(values.get(name))
    ]


def clean_impact_details(value: str | None) -> tuple[str | None, list[str]]:
    """Plain text, trimmed; None when blank."""
    if value is None:
        return None, []
    text = value.strip()
    if not text:
        return None, []
    if len(text) > IMPACT_DETAILS_MAX:
        return text, ["value_too_long"]
    return text, []


def order_problems(current: Iterable[str], wanted: Iterable[str]) -> list[str]:
    """A reorder must name every value of the list exactly once."""
    have, sent = list(current), list(wanted)
    if sorted(have) != sorted(sent) or len(set(sent)) != len(sent):
        return ["order_must_list_every_value"]
    return []
