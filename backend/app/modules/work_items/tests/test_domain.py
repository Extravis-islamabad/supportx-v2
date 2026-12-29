"""Work item domain rules without I/O (WP-020). Test names cite docs/specs/parity/01 criteria."""

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import get_args

import pytest

from app.modules.work_items.domain.change_boards import FIELD_PROBLEMS as BOARD_PROBLEMS
from app.modules.work_items.domain.changes import CHANGE_MODEL
from app.modules.work_items.domain.clarifications import FIELD_PROBLEMS as CLARIFICATION_PROBLEMS
from app.modules.work_items.domain.classification import (
    DEFAULT_MATRIX,
    SCALE_CODES,
    Impact,
    MatrixError,
    Priority,
    PrioritySource,
    Scale,
    Urgency,
    check_matrix,
    compute_priority,
)
from app.modules.work_items.domain.delegations import FIELD_PROBLEMS as DELEGATION_PROBLEMS
from app.modules.work_items.domain.drafts import FIELD_PROBLEMS as DRAFT_PROBLEMS
from app.modules.work_items.domain.kept_informed import FIELD_PROBLEMS as KEPT_PROBLEMS
from app.modules.work_items.domain.lifecycle import (
    DEFAULT_STATUSES,
    DEFAULT_TRANSITIONS,
    USER_ACTIONS,
    DefaultStatus,
    Lifecycle,
    LifecycleError,
    PauseClock,
    ReasonList,
    ReasonMode,
    StatusCategory,
    StatusDef,
    TransitionDef,
    WorkItemAction,
    after_assignment,
    default_lifecycle,
    move_pause_clock,
    reason_problems,
)
from app.modules.work_items.domain.releases import DETAIL_FIELDS, RELEASE_MODEL
from app.modules.work_items.domain.types import (
    FIELD_PROBLEMS,
    INCIDENT,
    TYPES,
    Channel,
    WorkItemType,
    WorkItemTypeCode,
    channel_problems,
    clean_subject,
    clean_tags,
    parse_display_id,
)
from app.modules.work_items.service.approver_changes import (
    FIELD_PROBLEMS as APPROVER_CHANGE_PROBLEMS,
)
from app.modules.work_items.service.change_windows import FIELD_PROBLEMS as WINDOW_PROBLEMS
from app.modules.work_items.service.incident_children import CHILD_PROBLEMS
from app.modules.work_items.service.major_incidents import FIELD_PROBLEMS as MAJOR_PROBLEMS
from app.modules.work_items.service.parts import Relation
from app.modules.work_items.service.record_copies import FIELD_PROBLEMS as COPY_PROBLEMS
from app.modules.work_items.service.text_templates import FIELD_PROBLEMS as TEMPLATE_PROBLEMS
from app.modules.work_items.service.work_items import RELEASE_DEPLOYED_STAGES
from app.shared.domain import InvalidTransition

S = DefaultStatus
A = WorkItemAction

# Appendix A, "Allowed transitions" (user actions only; assign/unassign are automatic).
APPENDIX_A: dict[str, set[WorkItemAction]] = {
    S.NEW: {A.START_WORK, A.RESOLVE, A.CANCEL},
    S.ASSIGNED: {A.START_WORK, A.WAIT_REQUESTER, A.WAIT_THIRD_PARTY, A.RESOLVE, A.CANCEL},
    S.IN_PROGRESS: {A.WAIT_REQUESTER, A.WAIT_THIRD_PARTY, A.RESOLVE, A.CANCEL},
    S.AWAITING_REQUESTER: {A.RESUME, A.RESOLVE, A.CANCEL},
    S.AWAITING_THIRD_PARTY: {A.RESUME, A.RESOLVE, A.CANCEL},
    S.RESOLVED: {A.CLOSE, A.REOPEN},
    S.CLOSED: {A.REOPEN},
    S.CANCELED: {A.UNDO_CANCEL},
    S.MERGED: set(),
}


def test_req_inc_045_ac2_only_appendix_a_transitions() -> None:
    lifecycle = default_lifecycle()
    for status, expected in APPENDIX_A.items():
        assert set(lifecycle.actions_from(status)) == expected, status


def test_req_wi_010_ac2_action_order_fixed_across_statuses() -> None:
    lifecycle = default_lifecycle()
    order = list(USER_ACTIONS)
    for status in lifecycle.statuses:
        offered = lifecycle.actions_from(status)
        assert offered == [a for a in order if a in offered]  # always the global order


def test_req_inc_044_ac1_every_status_has_one_category() -> None:
    by_code = {s.code: s.category for s in DEFAULT_STATUSES}
    assert by_code[S.IN_PROGRESS] == StatusCategory.OPEN  # work in progress never pauses the SLA
    assert {by_code[S.AWAITING_REQUESTER], by_code[S.AWAITING_THIRD_PARTY]} == {
        StatusCategory.PAUSED
    }
    assert by_code[S.MERGED] == StatusCategory.CLOSED


def test_req_inc_046_unknown_or_system_moves_are_refused() -> None:
    lifecycle = default_lifecycle()
    with pytest.raises(InvalidTransition):
        lifecycle.transition(S.CLOSED, A.RESOLVE)
    assert lifecycle.target(S.NEW, A.ASSIGN, before_cancel=None) == S.ASSIGNED
    # undo_cancel returns to where it was; without a record of that, it cannot run.
    assert lifecycle.target(S.CANCELED, A.UNDO_CANCEL, before_cancel=S.IN_PROGRESS) == S.IN_PROGRESS
    with pytest.raises(InvalidTransition):
        lifecycle.target(S.CANCELED, A.UNDO_CANCEL, before_cancel=None)


@pytest.mark.parametrize(
    ("transitions", "message"),
    [
        ([TransitionDef("nowhere", A.RESOLVE, S.RESOLVED)], "unknown status"),
        ([TransitionDef(S.NEW, A.RESOLVE, "nowhere")], "unknown status"),
        ([TransitionDef(S.NEW, A.RESOLVE, None)], "only undo_cancel"),
        ([TransitionDef(S.NEW, A.RESOLVE, S.MERGED)], "system only"),
        (
            [TransitionDef(S.NEW, A.RESOLVE, S.RESOLVED, ReasonMode.NONE, ReasonList.PAUSE)],
            "asks for no reason",
        ),
        ([TransitionDef(S.NEW, A.RESOLVE, S.RESOLVED)] * 2, "defined twice"),
    ],
)
def test_req_wi_009_ac4_broken_lifecycles_are_refused_with_a_reason(
    transitions: list[TransitionDef], message: str
) -> None:
    with pytest.raises(LifecycleError, match=message):
        Lifecycle.build(DEFAULT_STATUSES, transitions)


def test_req_inc_047_ac1_pause_and_cancel_need_a_reason() -> None:
    lifecycle = default_lifecycle()
    wait = lifecycle.transition(S.IN_PROGRESS, A.WAIT_REQUESTER)
    codes = ["more_information", "other"]
    assert reason_problems(wait, code=None, text=None, allowed_codes=codes) == [
        ("reason_code", "required")
    ]
    assert reason_problems(wait, code="more_information", text=None, allowed_codes=codes) == []
    assert reason_problems(wait, code="other", text=" ", allowed_codes=codes) == [
        ("reason_text", "required")
    ]
    assert reason_problems(wait, code="made_up", text=None, allowed_codes=codes) == [
        ("reason_code", "invalid_choice")
    ]
    start = lifecycle.transition(S.ASSIGNED, A.START_WORK)
    assert reason_problems(start, code="x", text="why", allowed_codes=[]) == [
        ("reason_code", "not_allowed"),
        ("reason_text", "not_allowed"),
    ]
    undo = lifecycle.transition(S.CANCELED, A.UNDO_CANCEL)
    assert reason_problems(undo, code=None, text=None, allowed_codes=[]) == []
    assert reason_problems(undo, code=None, text="x" * 501, allowed_codes=[]) == [
        ("reason_text", "value_too_long")
    ]


def test_req_inc_050_assignment_moves_only_from_new_and_assigned() -> None:
    lifecycle = default_lifecycle()
    assert after_assignment(lifecycle, S.NEW, had_technician=False, has_technician=True) == A.ASSIGN
    assert (
        after_assignment(lifecycle, S.ASSIGNED, had_technician=True, has_technician=False)
        == A.UNASSIGN
    )
    # In progress stays in progress (REQ-INC-050 AC4); a group-only change moves nothing.
    assert (
        after_assignment(lifecycle, S.IN_PROGRESS, had_technician=False, has_technician=True)
        is None
    )
    assert after_assignment(lifecycle, S.NEW, had_technician=False, has_technician=False) is None


def test_req_inc_044_ac2_pause_clock_adds_up() -> None:
    start = datetime(2026, 10, 24, 9, 0, tzinfo=UTC)
    clock = PauseClock(None, 0)
    clock = move_pause_clock(clock, old=StatusCategory.OPEN, new=StatusCategory.PAUSED, now=start)
    assert clock == PauseClock(start, 0)
    later = start + timedelta(minutes=90)
    clock = move_pause_clock(clock, old=StatusCategory.PAUSED, new=StatusCategory.OPEN, now=later)
    assert clock == PauseClock(None, 5400)
    # Moving between two paused statuses keeps the running pause.
    paused = move_pause_clock(clock, old=StatusCategory.OPEN, new=StatusCategory.PAUSED, now=later)
    same = move_pause_clock(
        paused, old=StatusCategory.PAUSED, new=StatusCategory.PAUSED, now=later + timedelta(hours=1)
    )
    assert same == paused


def test_req_inc_008_ac2_values_ranked_on_single_scales() -> None:
    assert list(SCALE_CODES[Scale.IMPACT]) == [
        "one_person",
        "team",
        "department_or_site",
        "organisation",
    ]
    assert list(SCALE_CODES[Scale.URGENCY]) == ["low", "medium", "high", "critical"]
    # No value appears on two scales (no "high" impact next to "affects user").
    assert not set(Impact) & set(Urgency)


def test_req_inc_009_ac1_default_matrix_is_full() -> None:
    check_matrix(DEFAULT_MATRIX)
    assert len(DEFAULT_MATRIX) == 16
    broken = dict(DEFAULT_MATRIX)
    del broken[("team", "low")]
    with pytest.raises(MatrixError):
        check_matrix(broken)


def test_req_inc_009_ac2_matrix_gives_p1_for_organisation_critical() -> None:
    computed = compute_priority("organisation", "critical", DEFAULT_MATRIX)
    assert (computed.priority, computed.source) == (Priority.P1, PrioritySource.MATRIX)
    assert compute_priority("one_person", "low", DEFAULT_MATRIX).priority == Priority.P4


def test_req_inc_011_ac1_unknown_impact_and_urgency_use_the_default() -> None:
    computed = compute_priority(None, None, DEFAULT_MATRIX, "p3")
    assert (computed.priority, computed.source) == ("p3", PrioritySource.DEFAULT)
    # Only urgency known: the lowest impact stands in.
    assert compute_priority(None, "critical", DEFAULT_MATRIX).priority == "p3"


def test_type_fields_and_values() -> None:
    assert clean_subject("  Mail   is down ") == ("Mail is down", [])
    assert clean_subject("   ")[1] == ["required"]
    assert clean_subject("x" * 251)[1] == ["value_too_long"]
    assert clean_tags(["vpn", "VPN", " wifi "]) == (["vpn", "wifi"], [])
    assert clean_tags(["<script>"])[1] == ["invalid_tag"]
    assert clean_tags([f"t{i}" for i in range(21)])[1] == ["too_many_items"]


def test_req_inc_005_ac3_only_phone_and_walk_up_are_chosen() -> None:
    assert channel_problems(Channel.PHONE) == []
    assert channel_problems(Channel.WALK_UP) == []
    assert channel_problems(None) == []
    for reserved in (Channel.EMAIL, Channel.MONETX, Channel.PORTAL, Channel.API):
        assert channel_problems(reserved) == ["channel_reserved"]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("INC-12", ("INC", 12)),
        ("inc-12", ("INC", 12)),
        (" 12 ", (None, 12)),
        ("abc", (None, None)),
    ],
)
def test_req_wi_002_ac5_display_id_forms(
    value: str, expected: tuple[str | None, int | None]
) -> None:
    assert parse_display_id(value, "INC") == expected


def test_req_wi_001_ac2_a_type_is_a_registry_entry() -> None:
    """A new type needs a registry entry, not engine code: prefix, counter, permissions."""
    problem = WorkItemType(
        code=WorkItemTypeCode.PROBLEM,
        path="problems",
        default_prefix="PRB",
        feature="problem",
        permission_prefix="problems",
    )
    assert problem.counter_key == "WI_PROBLEM"
    assert problem.permission("view") == "problems.view"
    assert Lifecycle.build(problem.statuses, problem.transitions).statuses  # default life cycle
    assert TYPES[WorkItemTypeCode.INCIDENT] is INCIDENT
    assert INCIDENT.counter_key == "WI_INCIDENT"


def test_every_field_problem_code_is_registered_for_labels() -> None:
    """Field codes built from (field, code) pairs must be in FIELD_PROBLEMS (the label check)."""
    found: set[str] = set()
    # A (field, code) pair, unless it is a membership test (`x in ("a", "b")`) or a module
    # constant (`NAME = ("a", "b")`): those are sets of values, never a field problem (lane A,
    # #1055: ("met", "breached") and ("asset", "ci") failed this test). Comments are left out.
    pair = re.compile(
        r"(?P<pre>\bin\s*|^[ \t]*[A-Z_][A-Z0-9_]*(?:\s*:\s*[^=\n]+)?\s*=\s*)?"
        r'\(\s*"[a-z_]+",\s*"(?P<code>[a-z_]+)"\s*\)',
        re.MULTILINE,
    )
    comment = re.compile(r'#[^\n"]*$', re.MULTILINE)
    keyword = re.compile(r'field_code="([a-z_]+)"')
    # The pattern itself: a raised pair counts; a membership test and a constant do not.
    probe = 'raise _errors([("x", "bad")])\nif k in ("a", "b"):\nKINDS = ("c", "d")\n'
    assert [m["code"] for m in pair.finditer(probe) if not m["pre"]] == ["bad"]
    for source in (Path(__file__).parents[1]).rglob("*.py"):
        if "tests" in source.parts:
            continue
        text = comment.sub("", source.read_text(encoding="utf-8"))
        found |= {m["code"] for m in pair.finditer(text) if not m["pre"]}
        found |= set(keyword.findall(text))
    # Pairs that are not field problems: unit kinds, role scopes, field-name tuples, notification
    # recipient kinds (service/notifications.py).
    found -= {
        "proactive",  # the problem type pick list (domain/templates.py), not a field problem
        "site",
        "group",
        "all",
        "own",
        "technician_id",
        "followers",
        "group_head",
    }
    found -= {s.code for s in RELEASE_MODEL.statuses}  # releases' seeded moves (from, to)
    found -= {s.code for s in CHANGE_MODEL.statuses}  # changes' seeded moves (WP-045a)
    found -= set(RELEASE_DEPLOYED_STAGES)  # the stages a "deployed" release is in (WP-058b S5a)
    # A release's own field names: (start, end) pairs and (name, limit) checks, not problems.
    found -= set(DETAIL_FIELDS)
    # WP-044c: a repeat rule's match and outcome codes, and a notification's condition fields.
    found -= {"status_category"}
    # WP-045b: a board mapping's (key, unit kind) pairs and the change-only settings' names.
    found -= {"template", "cab_every_match"}
    # S5b: a layout's default label place.
    found -= {"top"}
    # The boards', the change windows' and the text templates' codes come from their own sets.
    known = (
        FIELD_PROBLEMS
        | BOARD_PROBLEMS
        | WINDOW_PROBLEMS
        | MAJOR_PROBLEMS
        | TEMPLATE_PROBLEMS
        | DRAFT_PROBLEMS
        | COPY_PROBLEMS
        | KEPT_PROBLEMS
        | CHILD_PROBLEMS
        | APPROVER_CHANGE_PROBLEMS
        | CLARIFICATION_PROBLEMS
        | DELEGATION_PROBLEMS
    )
    # WP-046b S2: how a link reads from each side (parts._SIDES), not problems.
    found -= set(get_args(Relation))
    assert found <= known, sorted(found - known)


def test_status_def_codes_are_unique() -> None:
    codes = [s.code for s in DEFAULT_STATUSES]
    assert len(codes) == len(set(codes))
    assert {t.from_status for t in DEFAULT_TRANSITIONS} <= set(codes)
    assert StatusDef("x", StatusCategory.OPEN, "#000000").system is False


def test_a_display_id_copied_from_a_screen_parses_without_its_marks() -> None:
    """Isolation rule (2026-10-29): screens wrap values in FSI…PDI; a paste carries them."""
    from app.modules.work_items.domain.types import parse_display_id  # noqa: PLC0415

    assert parse_display_id("\u2068INC-12\u2069", "INC") == ("INC", 12)
    assert parse_display_id(" \u2066inc-7\u2069 ", "INC") == ("INC", 7)
