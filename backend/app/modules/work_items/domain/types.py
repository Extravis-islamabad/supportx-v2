"""Work item types and the fields every type shares (WP-020; ADR-026, architecture.md §6.2).

Pure domain code, no I/O. One engine serves every ticket-like record: a type is a registry entry
(its prefix, licence feature, permission namespace, default life cycle and allowed fields), never
a fork of the engine. WP-020 registers incidents; service requests, problems, changes and
releases register themselves here with their own seed data (and an extension table for fields
only they have).
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from app.modules.work_items.domain.changes import (
    CHANGE_MODEL,
    CHANGE_REASONS,
    CHANGE_ROLES,
    CHANGE_TYPES,
)
from app.modules.work_items.domain.changes import DETAIL_FIELDS as CHANGE_DETAIL_FIELDS
from app.modules.work_items.domain.changes import OUTCOME_STAGES as CHANGE_OUTCOME_STAGES
from app.modules.work_items.domain.changes import PLAN_SECTIONS as CHANGE_PLAN_SECTIONS
from app.modules.work_items.domain.changes import SEGREGATED_ROLES as CHANGE_SEGREGATED_ROLES
from app.modules.work_items.domain.changes import STAGE_APPROVALS as CHANGE_STAGE_APPROVALS
from app.modules.work_items.domain.changes import STAGE_OUTCOMES as CHANGE_STAGE_OUTCOMES
from app.modules.work_items.domain.lifecycle import (
    DEFAULT_STATUSES,
    DEFAULT_TRANSITIONS,
    GUIDED_PROBLEM_TRANSITIONS,
    PROBLEM_STATUSES,
    PROBLEM_TRANSITIONS,
    SERVICE_REQUEST_STATUSES,
    SERVICE_REQUEST_TRANSITIONS,
    StatusDef,
    TransitionDef,
)
from app.modules.work_items.domain.releases import (
    DETAIL_FIELDS,
    DOWNTIME_KINDS,
    OUTCOME_STAGES,
    PLAN_SECTIONS,
    RELEASE_MODEL,
    RELEASE_REASONS,
    RELEASE_ROLES,
    RELEASE_TYPES,
    STAGE_APPROVALS,
)
from app.modules.work_items.domain.stages import SetBy, StageModel
from app.shared.labels import strip_isolates

SUBJECT_MAX = 250
DESCRIPTION_MAX = 100_000  # sanitised HTML, characters
TAG_MAX = 40
TAGS_MAX = 20
_TAG = re.compile(r"^[\w][\w .\-]{0,39}$", re.UNICODE)
# Every type's own life cycle; a type may seed more, which a template chooses (WP-044a s4).
STANDARD_LIFECYCLE = "standard"
GUIDED_ANALYSIS = "guided_analysis"  # problems: the major problem template's (REQ-PRB-025)


class WorkItemTypeCode(StrEnum):
    """Every ticket-like type (only those in TYPES are built)."""

    INCIDENT = "incident"
    SERVICE_REQUEST = "service_request"
    PROBLEM = "problem"
    CHANGE = "change"
    RELEASE = "release"


class Channel(StrEnum):
    """Where a work item came from (REQ-INC-005). Set by the entry point, not by hand."""

    PHONE = "phone"
    WALK_UP = "walk_up"
    EMAIL = "email"
    PORTAL = "portal"
    CHAT = "chat"
    VIRTUAL_AGENT = "virtual_agent"
    TEAMS = "teams"
    SLACK = "slack"
    WHATSAPP = "whatsapp"
    MOBILE_APP = "mobile_app"
    API = "api"
    MONETX = "monetx"
    ALERT_WEBHOOK = "alert_webhook"


# The only channels a person chooses: the rest are set by the entry point that created it.
CHOSEN_CHANNELS = frozenset({Channel.PHONE, Channel.WALK_UP})


@dataclass(frozen=True)
class WorkItemType:
    """One registered type."""

    code: WorkItemTypeCode
    path: str  # API path segment: /api/v1/<path>
    default_prefix: str  # display ID prefix until a tenant renames it
    feature: str  # licence feature (entitlement interface)
    permission_prefix: str  # <prefix>.view, <prefix>.edit ...
    statuses: Sequence[StatusDef] = DEFAULT_STATUSES
    transitions: Sequence[TransitionDef] = DEFAULT_TRANSITIONS
    fields: frozenset[str] = field(default_factory=frozenset)
    # More transition sets on the same statuses, by code; the template chooses one.
    other_lifecycles: Mapping[str, Sequence[TransitionDef]] = field(default_factory=dict)

    @property
    def lifecycles(self) -> Mapping[str, Sequence[TransitionDef]]:
        """Every seeded transition set, the standard one first."""
        return {STANDARD_LIFECYCLE: self.transitions, **self.other_lifecycles}

    # A staged type (ADR-041): its stages, paths and listed status moves. None: no stages, and
    # status changes run through the named actions of `transitions` (incidents, requests).
    stages: StageModel | None = None
    # Pick lists only this type has, seeded per tenant: list code → (value code, colour).
    own_lists: Mapping[str, tuple[tuple[str, str | None], ...]] = field(default_factory=dict)
    # Fields only this type has (an extension table): templates may name them in stage rules.
    own_fields: frozenset[str] = frozenset()
    # Engine parts a type opts into (WP-058a s4): named roles held per record, rich-text plan
    # sections, and stages that record an outcome.
    roles: tuple[str, ...] = ()
    plan_sections: tuple[str, ...] = ()
    outcome_stages: frozenset[str] = frozenset()
    # Roles the record's own fields hold (role -> field): shown and resolved from the record,
    # never from role holders, and changed where the field is (QA-2026-11-11 F-02).
    record_roles: Mapping[str, str] = field(default_factory=dict)
    # Roles whose holders may never approve the record (segregation of duties, REQ-CHG-039).
    segregated_roles: tuple[str, ...] = ()
    # Each outcome stage's own codes; empty: the release's (domain/releases.outcomes_for).
    stage_outcomes: Mapping[str, frozenset[str]] = field(default_factory=dict)
    # Seeded stage approvals (stage -> settings; REQ-REL-031), copied per tenant on first use.
    stage_approvals: Mapping[str, Mapping[str, object]] = field(default_factory=dict)

    @property
    def counter_key(self) -> str:
        """The display-ID counter, by type so a renamed prefix keeps counting (ADR-026)."""
        return f"WI_{self.code.upper()}"

    def permission(self, action: str) -> str:
        """`incidents.view` for action `view`."""
        return f"{self.permission_prefix}.{action}"


COMMON_FIELDS = frozenset(
    {
        "subject",
        "description",
        "requester_id",
        "on_behalf_of_id",
        "channel",
        "site_id",
        "department_id",
        "group_id",
        "technician_id",
        "category_id",
        "impact",
        "urgency",
        "priority",
        "tags",
    }
)

INCIDENT = WorkItemType(
    code=WorkItemTypeCode.INCIDENT,
    path="incidents",
    default_prefix="INC",
    feature="incident",
    permission_prefix="incidents",
    fields=COMMON_FIELDS,
)

# WP-030 (REQ-SR-001..004): its own SR counter, life cycle and permissions (`requests.*`, the
# names identity reserved for it). A new one always comes from a catalog item (REQ-SR-001).
SERVICE_REQUEST = WorkItemType(
    code=WorkItemTypeCode.SERVICE_REQUEST,
    path="service-requests",
    default_prefix="SR",
    feature="service_request",
    permission_prefix="requests",
    statuses=SERVICE_REQUEST_STATUSES,
    transitions=SERVICE_REQUEST_TRANSITIONS,
    fields=COMMON_FIELDS,
)

# WP-044a (REQ-PRB-001..003, -009, -023): its own PRB counter, the Appendix A life cycle and
# permissions (`problems.*`, moved from identity's reserved list as requests.* was). Licensed
# with `problem` (Professional). Its own fields (type, root cause category, outage window, the
# known error ...) come with WP-044a s2 and WP-044b.
PROBLEM = WorkItemType(
    code=WorkItemTypeCode.PROBLEM,
    path="problems",
    default_prefix="PRB",
    feature="problem",
    permission_prefix="problems",
    statuses=PROBLEM_STATUSES,
    transitions=PROBLEM_TRANSITIONS,
    fields=COMMON_FIELDS,
    other_lifecycles={GUIDED_ANALYSIS: GUIDED_PROBLEM_TRANSITIONS},
)


def staged_statuses(model: StageModel) -> tuple[StatusDef, ...]:
    """A staged type's statuses as the shared engine sees them (category, colour, system)."""
    return tuple(
        StatusDef(s.code, s.category, s.colour, system=s.set_by == SetBy.SYSTEM)
        for s in model.statuses
    )


# WP-058a (REQ-REL-001..006): releases move through the stages of file 06 Appendix A; no named
# actions (`transitions` empty), every move is a listed status transition (ADR-041 §4).
RELEASE = WorkItemType(
    code=WorkItemTypeCode.RELEASE,
    path="releases",
    default_prefix="REL",
    feature="release",
    permission_prefix="releases",
    statuses=staged_statuses(RELEASE_MODEL),
    transitions=(),
    fields=COMMON_FIELDS,
    stages=RELEASE_MODEL,
    own_fields=frozenset(DETAIL_FIELDS),
    roles=RELEASE_ROLES,
    # VMQA-51: the requester role is the record's requester (as a change's), never a second copy
    # that the header and the Roles tab could disagree on.
    record_roles={"requester": "requester_id"},
    plan_sections=PLAN_SECTIONS,
    outcome_stages=OUTCOME_STAGES,
    stage_approvals=STAGE_APPROVALS,
    own_lists={
        "release_type": RELEASE_TYPES,
        "release_reason": tuple((code, None) for code in RELEASE_REASONS),
        "downtime_kind": tuple((code, None) for code in DOWNTIME_KINDS),
    },
)

# Changes (WP-045a S1, file 05): a staged type on the same engine; its own fields, types and
# boards come in the next sessions.
CHANGE = WorkItemType(
    code=WorkItemTypeCode.CHANGE,
    path="changes",
    default_prefix="CHG",
    feature="change",
    permission_prefix="changes",
    statuses=staged_statuses(CHANGE_MODEL),
    transitions=(),
    fields=COMMON_FIELDS,
    stages=CHANGE_MODEL,
    roles=CHANGE_ROLES,
    record_roles={"requester": "requester_id", "change_owner": "technician_id"},
    plan_sections=CHANGE_PLAN_SECTIONS,
    outcome_stages=CHANGE_OUTCOME_STAGES,
    stage_outcomes=CHANGE_STAGE_OUTCOMES,
    segregated_roles=CHANGE_SEGREGATED_ROLES,
    stage_approvals=CHANGE_STAGE_APPROVALS,
    own_fields=frozenset(CHANGE_DETAIL_FIELDS),
    own_lists={
        "change_type": CHANGE_TYPES,
        "change_reason": tuple((code, None) for code in CHANGE_REASONS),
    },
)

TYPES: Mapping[WorkItemTypeCode, WorkItemType] = {
    INCIDENT.code: INCIDENT,
    SERVICE_REQUEST.code: SERVICE_REQUEST,
    PROBLEM.code: PROBLEM,
    CHANGE.code: CHANGE,
    RELEASE.code: RELEASE,
}
# Every type whose permissions are in the catalogue (a superset of TYPES while one is built).
PERMISSION_TYPES: tuple[WorkItemType, ...] = (INCIDENT, SERVICE_REQUEST, PROBLEM, CHANGE, RELEASE)


# --- value rules shared by every type -------------------------------------------------------------


def clean_subject(value: str) -> tuple[str, list[str]]:
    """Trimmed subject, plus problem codes."""
    text = " ".join(value.split())
    if not text:
        return text, ["required"]
    if len(text) > SUBJECT_MAX:
        return text, ["value_too_long"]
    return text, []


def clean_tags(values: Sequence[str]) -> tuple[list[str], list[str]]:
    """Unique tags in first-seen order (case-insensitive), plus problem codes."""
    seen: dict[str, str] = {}
    for raw in values:
        tag = " ".join(raw.split())
        if not tag:
            continue
        if not _TAG.fullmatch(tag):
            return [], ["invalid_tag"]
        seen.setdefault(tag.casefold(), tag)
    tags = list(seen.values())
    if len(tags) > TAGS_MAX:
        return tags, ["too_many_items"]
    return tags, []


def channel_problems(channel: str | None) -> list[str]:
    """A client may only choose the phone or walk-up channel (REQ-INC-005 AC3)."""
    if channel is None or channel in CHOSEN_CHANNELS:
        return []
    return ["channel_reserved"]


def parse_display_id(value: str, prefix: str) -> tuple[str | None, int | None]:
    """`INC-12`, `inc-12` or `12` → (prefix or None, number); (None, None) when not an ID.

    Directional isolates are ignored: an ID copied from a screen may carry them.
    """
    text = strip_isolates(value).strip().upper()
    match = re.fullmatch(r"(?:([A-Z]{2,6})-)?(\d{1,18})", text)
    if match is None:
        return None, None
    del prefix  # the caller compares the prefix; kept in the signature for clarity of use
    return match.group(1), int(match.group(2))


# Every field problem code this module returns (errors.field.<code> labels, checked in CI by
# tests/test_error_labels.py, which reads FIELD_PROBLEMS sets).
FIELD_PROBLEMS = frozenset(
    {
        # The survey engine (SV1, domain/surveys.py): a list's size, a value's form, the one
        # rating a survey needs, one enabled survey per type, and republish warnings.
        "invalid_count",
        "invalid_type",
        "one_rating_required",
        "survey_definition_conflict",
        "level_dropped",
        "kind_changed",
        # REQ-AST-025: an asset that is not there or not yours to see, and the per-record cap.
        "asset_not_found",
        # WP-053 S5 (REQ-CMDB-019, -020): a CI the person may not link, the per-record cap, and
        # an incident's downtime is the actual one it caused.
        "ci_not_linkable",
        "too_many_cis",
        "incident_actual_only",
        # WP-047a S1 (REQ-SR-014 AC2): above the item's maximum, with the maximum.
        "quantity_over_max",
        # WP-046a S1 (REQ-INC-073..075): task details, template tasks and dependencies.
        "dependency_loop",
        "needs_scheduled_start",
        "too_many_assets",
        "required",
        "chair_inactive",  # D-146: the approval chair must be an active person
        "fulfiller_required",  # D-154: a request is fulfilled only with a technician on it
        "not_in_past",  # WP-045a: a retrospective change's actual times (REQ-CHG-004)
        # WP-044c S1 (REQ-PRB-021): a template for requesters is for everyone.
        "limited_template_for_requesters",
        "template_not_offered",
        "too_many_values",  # more than 50 groups (the shared errors.field label)
        # WP-020f: closure rules and closing settings.
        "required_to_resolve",
        "required_to_close",
        "auto_close_needs_notifications",
        "not_for_this_status",
        "out_of_range",
        "invalid_value",
        "value_too_long",
        # WP-030 s2: a rejection's reason; an approval's comment when the item requires one.
        "reason_required",
        "comment_required",
        "invalid_choice",
        "not_allowed",
        "invalid_tag",
        "too_many_items",
        "channel_reserved",
        "user_not_found",
        "category_not_found",
        "category_disabled",
        "site_not_found",
        "department_not_found",
        "group_not_found",
        "technician_not_allowed",
        "technician_not_in_group",
        "group_not_yours",
        "group_required",
        "invalid_prefix",
        "due_in_past",  # a due date set by hand (REQ-SLA-028)
        "before_start",  # WP-044a: a problem's outage ends before it begins
        "not_a_technician",  # ADR-040: an investigator must work on problems
        "english_label_required",
        "unknown_language",
        "too_deep",
        # WP-020d: bulk jobs
        "too_many_records",
        # WP-020e: worklogs and links
        "end_before_start",
        "end_or_duration_required",
        "duration_mismatch",
        "already_linked",
        "change_would_loop",  # WP-045d S1: a change cannot become part of its own child
        "cannot_link_itself",
        "cannot_merge_itself",
        "required_for_known_error",
        "approver_is_requester",
        "approver_not_eligible",
        "record_not_found",
        # WP-020b: conversation, followers, reply templates
        "not_allowed_for_notes",
        "invalid_email",
        "too_many",
        "replies_are_public",
        "cannot_see_record",
        "duplicate_name",
        # WP-020c: settings, pick lists, numbering and templates
        "invalid_colour",
        "matrix_incomplete",
        "value_required_by_system",
        "last_value",
        "order_must_list_every_value",
        "number_already_used",
        "template_not_found",
        "template_disabled",
        "default_required",
        "default_cannot_be_disabled",
        "default_cannot_be_removed",  # WP-044c D16: the default repeat rule
        "disabled_cannot_be_default",
        "unknown_field",
        "field_always_required",
        "hidden_required_needs_default",
        "fill_needs_see",
        "no_default_allowed",
        # WP-020c-FIX (D-086)
        "requester_always_needed",
        # WP-058a s2: stage rules on templates (ADR-041, REQ-REL-013)
        "unknown_stage",
        "hidden_cannot_be_required",
        "read_only_in_stage",
        "not_a_field",
        "required_to_leave_stage",  # WP-058a s3 (REQ-REL-018)
        "not_eligible",  # WP-058a s4: a role holder the role does not allow (REQ-REL-024)
        "role_disabled",
        "role_held_by_record",  # QA-2026-11-11 F-02: a change's requester and owner
        "would_loop",  # WP-058a s5: a release made the parent of its own parent (REQ-REL-037)
        # WP-058b S2 (REQ-REL-041): an ack names a conflict that is no longer there, or a block.
        "conflict_not_found",
        "conflict_blocks",
    }
)


# --- default categories (a starting tree; tenants edit it in WP-020c) -----------------------------

DEFAULT_CATEGORIES: Mapping[str, Mapping[str, tuple[str, ...]]] = {
    "hardware": {"laptop_or_desktop": (), "printer": (), "phone_or_mobile": (), "peripheral": ()},
    "software": {"email": (), "office_apps": (), "business_app": (), "operating_system": ()},
    "network": {"wifi": (), "vpn": (), "internet": (), "wired_network": ()},
    "access": {"account": (), "password": (), "permissions": ()},
    "other": {},
}
