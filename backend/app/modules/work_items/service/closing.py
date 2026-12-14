"""Resolving and closing in the one move path (WP-020f; REQ-INC-090, 093-095, 097).

`transition` calls `before_move` for every life-cycle move, so the record page, the API,
automation and later bulk and e-mail all obey the same closure rules and open-work checks.

Two ports for other modules:

* `register_open_work(kind, checker, completer)`: tasks, checklists and child incidents
  (WP-020e) and approvals (WP-030) report what is still open on a record;
* `register_requester_channel(name, reaches)` and `resolution_notified(...)`: a channel that
  can tell requesters (WP-023/024 e-mail, WP-028 portal) says, per tenant, whether it reaches
  them now (`reaches(session)`: None, or a reason code such as "mail_failing"), and tells this
  module when the requester was told of a resolution. Auto-close counts from that moment only
  (product owner, 2026-10-28), and neither switches on nor closes anything while no channel
  reaches the tenant's requesters (BUG-02, agreed with lane B 2026-10-29).
"""

import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, FieldError, ValidationFailed
from app.modules import metadata, sla
from app.modules.work_items.domain.closure import (
    CLOSURE_CODE,
    MOVE_FIELDS,
    RELEASE_CONDITIONS,
    RESOLUTION,
    REVIEW_COMPLETED,
    OpenItem,
    OpenWorkKind,
    decide_open_work,
    missing_fields,
    open_work_modes,
)
from app.modules.work_items.domain.lifecycle import StatusCategory, TransitionDef, WorkItemAction
from app.modules.work_items.domain.releases import EMERGENCY_PATH
from app.modules.work_items.domain.templates import (
    CONFIRMED_BY_REQUESTER,
    REJECTED_BY_APPROVAL,
    PickList,
)
from app.modules.work_items.domain.types import GUIDED_ANALYSIS, WorkItemTypeCode
from app.modules.work_items.infra.models import WorkItem
from app.modules.work_items.service.catalogue import Catalogue
from app.shared.history import Change
from app.shared.richtext import is_blank, sanitize_html

OpenWorkChecker = Callable[[AsyncSession, WorkItem], Awaitable[Sequence[OpenItem]]]
OpenWorkCompleter = Callable[[AsyncSession, WorkItem], Awaitable[None]]

_checkers: dict[OpenWorkKind, tuple[OpenWorkChecker, OpenWorkCompleter | None]] = {}
# Per tenant: None when the channel reaches this tenant's requesters now, else why not.
ChannelReach = Callable[[AsyncSession], Awaitable[str | None]]
_requester_channels: dict[str, ChannelReach] = {}

# The moves this module looks at.
RESOLVE = WorkItemAction.RESOLVE
CLOSE = WorkItemAction.CLOSE
DONE_MOVES = frozenset({RESOLVE, CLOSE})
REOPENING = frozenset({WorkItemAction.REOPEN})
# A problem's cause is confirmed only with a root cause written (WP-044b, REQ-PRB-025): in the
# standard and the guided life cycle alike, the move is `confirm_root_cause`.
CONFIRM_CAUSE = WorkItemAction.CONFIRM_ROOT_CAUSE


def register_open_work(
    kind: OpenWorkKind, checker: OpenWorkChecker, completer: OpenWorkCompleter | None = None
) -> None:
    """Report a kind of open work on a record (and, optionally, how to complete it)."""
    _checkers[kind] = (checker, completer)


def unregister_open_work(kind: OpenWorkKind) -> None:
    """Undo `register_open_work` (tests, module shutdown)."""
    _checkers.pop(kind, None)


def register_requester_channel(name: str, reaches: ChannelReach) -> None:
    """A channel that can tell requesters (e-mail, portal); `reaches` answers per tenant."""
    _requester_channels[name] = reaches


def unregister_requester_channel(name: str) -> None:
    """Undo `register_requester_channel` (tests, a channel switched off)."""
    _requester_channels.pop(name, None)


async def requester_channel_states(session: AsyncSession) -> dict[str, str | None]:
    """Each registered channel for the session's tenant: None if it reaches, else why not."""
    return {name: await reaches(session) for name, reaches in sorted(_requester_channels.items())}


async def requester_channels(session: AsyncSession) -> frozenset[str]:
    """Channels that reach the session's tenant's requesters now."""
    states = await requester_channel_states(session)
    return frozenset(name for name, reason in states.items() if reason is None)


async def open_items(session: AsyncSession, record: WorkItem) -> list[OpenItem]:
    """Everything still open on the record, from every registered kind."""
    items: list[OpenItem] = []
    for checker, _ in _checkers.values():
        items.extend(await checker(session, record))
    return items


@dataclass(frozen=True)
class MoveInput:
    """What a resolve or close brings with it."""

    resolution: str | None = None
    closure_code: str | None = None
    confirm_open_work: bool = False
    # The requester's confirmation, or auto-close standing in for it: the only moves that may set
    # "confirmed_by_requester", so reports tell it from a technician's closure (D-107, QA BUG-04).
    requester_confirmation: bool = False
    # An approval rejection that closes the record: the only move that sets "approval_rejected" (the
    # coordinator, 2026-12-11), even where an admin retired it, so the close never fails.
    approval_rejection: bool = False
    # A stage move's target before any automatic advance (completing a release's review closes
    # it in the same move): the status the move passes through (REQ-REL-051).
    passes_through: str | None = None


@dataclass
class MoveStep:
    """What `before_move` adds to the move: record values and history lines."""

    changes: dict[str, Any] = field(default_factory=dict)
    history: list[Change] = field(default_factory=list)


def _refused(problems: Sequence[tuple[str, str, Mapping[str, Any]]]) -> ValidationFailed:
    """422 `closure_rules`: one field error per missing or wrong field (same codes as the UI)."""
    return ValidationFailed(
        code="closure_rules",
        errors=[
            FieldError(
                field=f"body.{name}",
                code=code,
                message_key=f"errors.field.{code}",
                params=dict(params),
            )
            for name, code, params in problems
        ],
    )


async def before_move(
    session: AsyncSession,
    cat: Catalogue,
    record: WorkItem,
    action: WorkItemAction,
    given: MoveInput,
) -> MoveStep:
    """Closure rules and open work for a resolve or close; clearing on reopen (REQ-INC-097)."""
    step = MoveStep()
    if action in REOPENING:
        # History keeps the earlier resolution and closure code; the next resolve asks again.
        step.changes.update({RESOLUTION: None, CLOSURE_CODE: None, "resolution_notified_at": None})
        return step
    if action == CONFIRM_CAUSE:
        if _no_root_cause(record):
            raise _refused([("root_cause", "required_to_confirm_cause", {})])
        return step
    if action not in DONE_MOVES:
        return step
    if (
        action == RESOLVE
        and record.type == WorkItemTypeCode.SERVICE_REQUEST
        and record.technician_id is None
    ):
        # D-154 "E1 follows d" (Haider, 2026-11-10): a request is fulfilled only by someone.
        # Nobody is assigned for it; the automatic fulfilment waits too ("Ready to fulfil").
        raise _refused([("technician_id", "fulfiller_required", {})])
    if (
        action == RESOLVE
        and (record.first_response_breached or record.resolution_breached)
        and await sla.breach_reason_needed(session, record.type, record.id, breached=True)
    ):
        # REQ-SLA-021 AC1: with the tenant asking, a breached record resolves only once its
        # assignee says why (PUT .../sla/breach-reason; the console asks, then retries).
        raise _refused([("sla_breach_reason", "breach_reason_required", {})])
    if (
        action == CLOSE
        and record.type == WorkItemTypeCode.PROBLEM
        and record.approval_status == "pending"
    ):
        # REQ-PRB-054: a problem closes only once its approvals are decided.
        raise Conflict(code="approval_pending", params={"display_id": record.display_id})
    if action == CLOSE and _review_missing(cat, record):
        # REQ-PRB-053 (D-140 Q4): the review is a closure rule for major problems and the
        # priorities the tenant lists (P1 by default).
        raise _refused([("review_summary", "required_to_close", {})])
    _check_rules(cat, record, action, given, step, custom_keys=await _custom_keys(session, record))
    await _check_open_work(session, cat, record, given, step)
    if action == RESOLVE and _live_known_error(record):
        # Resolving a known error is its permanent fix: it retires, in the same save and history
        # entry (REQ-PRB-042 AC1).
        now = datetime.now(UTC)
        step.changes["known_error_retired_at"] = now
        step.history.append(Change("known_error_retired_at", None, now.isoformat()))
    return step


def review_required(cat: Catalogue, record: WorkItem) -> bool:
    """A problem that needs its review before closing: major ones, and the listed priorities."""
    return record.type == WorkItemTypeCode.PROBLEM and (
        record.lifecycle == GUIDED_ANALYSIS or record.priority in cat.review_required_priorities
    )


def _review_missing(cat: Catalogue, record: WorkItem) -> bool:
    return review_required(cat, record) and is_blank(record.review_summary or "")


# The status a release's review ends in (domain/releases.py STATUSES).
RELEASE_REVIEW_DONE = "review_completed"


def review_open(record: WorkItem, given: MoveInput, required: Sequence[str]) -> bool:
    """A release closing before its review is completed, when the rules or its path need it.

    The closure rules list it per tenant; an emergency release always needs its review
    (REQ-REL-012 AC2), whatever the rules say. Done: it is completed, or this move completes it.
    """
    if record.type != WorkItemTypeCode.RELEASE:
        return False
    if RELEASE_REVIEW_DONE in {record.status, given.passes_through}:
        return False
    return REVIEW_COMPLETED in required or record.stage_path == EMERGENCY_PATH


def _live_known_error(record: WorkItem) -> bool:
    return (
        record.type == WorkItemTypeCode.PROBLEM
        and record.known_error_at is not None
        and record.known_error_retired_at is None
    )


def _closure_code(cat: Catalogue, given: MoveInput) -> str | None:
    """Why the move's closure code is refused, or None when it may be set (or none is given).

    Two codes are the system's: the requester's confirmation (D-107) and an approval rejection
    (the coordinator, 2026-12-11). Only their own move sets them; the rejection even where an
    admin retired the code, so a rejection never fails to close.
    """
    code = given.closure_code
    if not code:
        return None
    if code == CONFIRMED_BY_REQUESTER and not given.requester_confirmation:
        return "requester_only"
    if code == REJECTED_BY_APPROVAL:
        return None if given.approval_rejection else "system_only"
    return None if code in cat.reason_codes(PickList.CLOSURE_CODE) else "invalid_choice"


def _check_rules(  # noqa: PLR0913 - the move and its context, explicit
    cat: Catalogue,
    record: WorkItem,
    action: WorkItemAction,
    given: MoveInput,
    step: MoveStep,
    *,
    custom_keys: frozenset[str],
) -> None:
    """The move's own field (resolution or closure code) and the closure rules (REQ-INC-094)."""
    problems: list[tuple[str, str, Mapping[str, Any]]] = []
    values: dict[str, Any] = {name: getattr(record, name, None) for name in _record_fields()}
    # Either move takes either field (a rule may ask for a closure code before resolving).
    text = sanitize_html(given.resolution) if given.resolution else None
    if text is not None and not is_blank(text):
        step.changes[RESOLUTION] = text
        if action == RESOLVE:
            step.changes["resolution_notified_at"] = None
        values[RESOLUTION] = text
    if (wrong := _closure_code(cat, given)) is not None:
        problems.append((CLOSURE_CODE, wrong, {}))
    elif given.closure_code:
        step.changes[CLOSURE_CODE] = given.closure_code
        values[CLOSURE_CODE] = given.closure_code
    required = _required(cat, action, custom_keys)
    if action == CLOSE and review_open(record, given, required):
        # REQ-REL-051 AC1: the release's review is not completed; the message says so.
        problems.append((REVIEW_COMPLETED, "review_required_to_close", {}))
    required = [name for name in required if name not in RELEASE_CONDITIONS]
    record_code = "required_to_resolve" if action == RESOLVE else "required_to_close"
    named = {name for name, _, _ in problems}
    for name in missing_fields(required, values, record.custom or {}):
        if name in named:  # already wrong (an unknown closure code): one problem per field
            continue
        # The move asks for the resolution and the closure code; the rest are on the record.
        problems.append((name, "required" if name in MOVE_FIELDS else record_code, {}))
    if problems:
        raise _refused(problems)


async def _check_open_work(
    session: AsyncSession, cat: Catalogue, record: WorkItem, given: MoveInput, step: MoveStep
) -> None:
    """Open work blocks, or needs an explicit confirmation that history records (REQ-INC-095)."""
    decision = decide_open_work(
        await open_items(session, record), open_work_modes(cat.closure.open_work)
    )
    if decision.blocking:
        raise Conflict(code="open_work_blocked", params=_listed(decision.blocking))
    if decision.to_confirm and not given.confirm_open_work:
        raise Conflict(code="open_work_unconfirmed", params=_listed(decision.to_confirm))
    if not decision.to_confirm:
        return
    # REQ-INC-095 AC4: the confirmation is in history, with the open items listed.
    step.history.append(Change("open_work_confirmed", None, [i.title for i in decision.to_confirm]))
    if cat.closure.complete_open_work:
        for kind in {i.kind for i in decision.to_confirm}:
            completer = _checkers.get(kind, (None, None))[1]
            if completer is not None:
                await completer(session, record)


def _listed(items: Sequence[OpenItem]) -> dict[str, str | int]:
    return {"count": len(items), "items": ", ".join(i.title for i in items)}


def _no_root_cause(record: WorkItem) -> bool:
    return record.type == WorkItemTypeCode.PROBLEM and is_blank(record.root_cause or "")


def _record_fields() -> tuple[str, ...]:
    return (
        RESOLUTION,
        CLOSURE_CODE,
        "category_id",
        "site_id",
        "department_id",
        "group_id",
        "technician_id",
        "impact",
        "urgency",
        "level",
        "description",
        "tags",
    )


async def _custom_keys(session: AsyncSession, record: WorkItem) -> frozenset[str]:
    return frozenset(await metadata.definitions(session, record.type))


def _required(cat: Catalogue, action: WorkItemAction, custom_keys: frozenset[str]) -> list[str]:
    """The rule's fields; a custom field removed since is not asked for (it cannot be filled)."""
    listed = cat.closure.resolve_requires if action == RESOLVE else cat.closure.close_requires
    return [
        name
        for name in listed
        if not name.startswith("custom.") or name.removeprefix("custom.") in custom_keys
    ]


def move_missing(record: WorkItem, step: TransitionDef) -> list[str]:
    """The fields the record's life cycle version requires for this move that it lacks.

    ADR-049 §4: per version, on top of the closure rules; the offer lists them and the move
    refuses while any is empty.
    """
    if not step.required_fields:
        return []
    values = {
        name: getattr(record, name, None)
        for name in step.required_fields
        if not name.startswith("custom.")
    }
    return missing_fields(step.required_fields, values, record.custom or {})


def check_move_fields(record: WorkItem, step: TransitionDef) -> None:
    """422 `closure_rules` naming each field the move still needs (`required_for_move`)."""
    missing = move_missing(record, step)
    if missing:
        raise _refused([(name, "required_for_move", {}) for name in missing])


async def missing_for(
    session: AsyncSession, cat: Catalogue, record: WorkItem, action: WorkItemAction
) -> list[str]:
    """Fields the record still lacks for a resolve, a close or confirming a problem's cause."""
    if action == CONFIRM_CAUSE:
        return ["root_cause"] if _no_root_cause(record) else []
    if action not in DONE_MOVES:
        return []
    values = {name: getattr(record, name, None) for name in _record_fields()}
    required = _required(cat, action, await _custom_keys(session, record))
    review = ["review_summary"] if action == CLOSE and _review_missing(cat, record) else []
    return review + missing_fields(required, values, record.custom or {})


async def resolution_notified(
    session: AsyncSession, record_id: uuid.UUID, *, event_at: datetime, at: datetime
) -> bool:
    """The requester was told of the resolution announced at `event_at`.

    Stamps the moment once per resolution; auto-close counts from it. False when the record is
    no longer resolved, was already stamped (a second channel, a retry), or was resolved again
    after `event_at`: a late notice of an earlier resolution never starts the clock (BUG-02).
    """
    stamped = await session.execute(
        update(WorkItem)
        .where(
            WorkItem.id == record_id,
            WorkItem.status_category == StatusCategory.RESOLVED.value,
            WorkItem.resolved_at <= event_at,
            WorkItem.resolution_notified_at.is_(None),
            WorkItem.deleted_at.is_(None),
        )
        .values(resolution_notified_at=at)
    )
    return bool(getattr(stamped, "rowcount", 0))
