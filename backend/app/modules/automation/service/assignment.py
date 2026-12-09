"""Auto-assignment inside a group (WP-029; REQ-ASG-002..004, 006, 011; D-097).

A group's set-up decides whether and how its new work is assigned. Candidates are the group's
members who may work the record (the record's module says who), filtered here by availability
(Away is never picked) and the load cap. The group's settings row is locked while choosing, so
records arriving at the same moment get distinct turns (REQ-ASG-003 AC2).
"""

import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SESSION_TENANT_KEY
from app.core.errors import Conflict
from app.modules.automation.domain.assignment import (
    AssignmentChoice,
    AssignMethod,
    Availability,
    Candidate,
    CandidateCheck,
    choose,
    weighted_load,
)
from app.modules.automation.events import AssignmentWaiting, AutomationChanged, AvailabilityChanged
from app.modules.automation.infra.models import (
    AssignmentSettings,
    AssignmentTurn,
    AutomationRun,
    AutomationTrigger,
    BusinessRule,
    TechnicianAvailability,
    Workflow,
)
from app.modules.automation.service.access import require_manage
from app.modules.automation.service.business_rules import invalid_fields
from app.modules.identity_access import Subject
from app.modules.organization import (
    GroupActor,
    active_unit_ids,
    may_manage_group,
    memberships,
)
from app.shared.events import record_event
from app.shared.history import (
    Change,
    Source,
    count_saves,
    history_page,
    people_names,
    record_changes,
    stale_version,
)

LOAD_CAP_MAX = 1000
SETTINGS_FIELDS = (
    "enabled",
    "method",
    "record_types",
    "on_create",
    "on_move",
    "unassigned_only",
    "count_paused",
    "load_cap",
)


@dataclass(frozen=True)
class Member:
    """A group member who may work the record, with the open records counting as load."""

    user_id: uuid.UUID
    open_priorities: Sequence[str]  # one priority code per open record (paused included or not)


# (count_paused) → members of the group who may work the record, with their open load.
MembersProvider = Callable[[bool], Awaitable[Sequence[Member]]]


async def group_settings(session: AsyncSession, group_id: uuid.UUID) -> AssignmentSettings | None:
    """A group's auto-assignment set-up, or None (never set up: off, D-097)."""
    found: AssignmentSettings | None = await session.scalar(
        select(AssignmentSettings).where(AssignmentSettings.group_id == group_id)
    )
    return found


async def save_group_settings(
    session: AsyncSession,
    group_id: uuid.UUID,
    values: Mapping[str, Any],
    *,
    expected_version: int,
    actor: Subject,
) -> AssignmentSettings:
    """Switch a group's auto-assignment on or off and set it up (If-Match; 0 for the first)."""
    # A group's auto-assignment is not one record type's: cross-area set-up (WP-048a S3).
    require_manage(actor)
    if not await active_unit_ids(session, "group", [group_id]):
        raise invalid_fields([("group_id", "group_not_found", {})])
    problems: list[tuple[str, str, Mapping[str, Any]]] = []
    method = values.get("method", AssignMethod.ROUND_ROBIN.value)
    if method not in {m.value for m in AssignMethod}:
        problems.append(("method", "invalid_choice", {}))
    cap = values.get("load_cap")
    if cap is not None and (
        not isinstance(cap, int) or isinstance(cap, bool) or not 1 <= cap <= LOAD_CAP_MAX
    ):
        problems.append(("load_cap", "out_of_range", {"min": 1, "max": LOAD_CAP_MAX}))
    if problems:
        raise invalid_fields(problems)
    current = await group_settings(session, group_id)
    version = current.version if current is not None else 0
    if version != expected_version:
        if current is None:
            raise Conflict(
                code="version_conflict",
                params={"expected_version": expected_version, "current_version": version},
            )
        raise await stale_version(session, current, expected_version=expected_version)
    context = session.info[SESSION_TENANT_KEY]
    changes = {name: values[name] for name in SETTINGS_FIELDS if name in values}
    if current is None:
        current = AssignmentSettings(
            tenant_id=context.tenant_id, group_id=group_id, version=1, **changes
        )
        current.created_by = current.updated_by = context.user_id
        session.add(current)
    else:
        for name, value in changes.items():
            setattr(current, name, value)
        current.version += 1
        current.updated_by = context.user_id
        current.updated_at = datetime.now(UTC)
    await session.flush()
    await record_event(
        session,
        AutomationChanged(
            kind="assignment_settings", definition_id=group_id, record_type=None, change="updated"
        ),
        aggregate_id=group_id,
        aggregate_version=current.version,
    )
    return current


async def availability(
    session: AsyncSession, user_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, Availability]:
    """Each person's state (no row: available, D-097)."""
    if not user_ids:
        return {}
    rows = await session.execute(
        select(TechnicianAvailability.user_id, TechnicianAvailability.state).where(
            TechnicianAvailability.user_id.in_(list(user_ids))
        )
    )
    found = {row.user_id: Availability(row.state) for row in rows}
    return {u: found.get(u, Availability.AVAILABLE) for u in user_ids}


AVAILABILITY_RECORD_TYPE = "technician_availability"


@dataclass(frozen=True)
class AvailabilityState:
    """Someone's state, and who set it when (QA WP-029 follow-up: "set Away by <name>")."""

    state: Availability
    changed_at: datetime | None
    changed_by: str | None


async def _named(session: AsyncSession, user_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, str]:
    names: dict[uuid.UUID, str] = {}
    for user_id in set(user_ids):
        found = await people_names(session, [str(user_id)])
        if found:
            names[user_id] = found[0]
    return names


async def step_owner(session: AsyncSession, ref: Mapping[str, Any]) -> uuid.UUID | None:
    """Who owns the business rule or trigger a history ref names, if anyone.

    D-154 rules: the owner hears when the person a step assigns could not be. A workflow's step
    names the workflow's owner. None for other steps (an SLA level has no owner).
    """
    found: uuid.UUID | None = None
    try:
        if ref.get("kind") == "business_rule" and ref.get("rule_id"):
            found = await session.scalar(
                select(BusinessRule.owner_id).where(
                    BusinessRule.id == uuid.UUID(str(ref["rule_id"]))
                )
            )
        elif ref.get("kind") == "trigger" and ref.get("trigger_id"):
            found = await session.scalar(
                select(AutomationTrigger.owner_id).where(
                    AutomationTrigger.id == uuid.UUID(str(ref["trigger_id"]))
                )
            )
        elif ref.get("kind") == "workflow" and ref.get("workflow_id"):
            # WP-048b S2: a workflow's set-technician step tells the workflow's owner.
            found = await session.scalar(
                select(Workflow.owner_id).where(Workflow.id == uuid.UUID(str(ref["workflow_id"])))
            )
    except ValueError:  # a ref from before ids were stored: nobody to name
        return None
    return found


async def away_user_ids(
    session: AsyncSession, user_ids: Sequence[uuid.UUID]
) -> frozenset[uuid.UUID]:
    """Which of `user_ids` set themselves Away (D-154 rules: a rule never assigns them)."""
    if not user_ids:
        return frozenset()
    rows = await session.scalars(
        select(TechnicianAvailability.user_id).where(
            TechnicianAvailability.user_id.in_(list(user_ids)),
            TechnicianAvailability.state == Availability.AWAY.value,
        )
    )
    return frozenset(rows.all())


async def availability_states(
    session: AsyncSession, user_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, AvailabilityState]:
    """Each person's state with its last change (no row: available, never changed)."""
    if not user_ids:
        return {}
    rows = (
        await session.execute(
            select(TechnicianAvailability).where(TechnicianAvailability.user_id.in_(list(user_ids)))
        )
    ).scalars()
    found = {row.user_id: row for row in rows}
    names = await _named(session, [r.changed_by for r in found.values() if r.changed_by])
    states: dict[uuid.UUID, AvailabilityState] = {}
    for user_id in user_ids:
        row = found.get(user_id)
        states[user_id] = (
            AvailabilityState(Availability.AVAILABLE, None, None)
            if row is None
            else AvailabilityState(
                Availability(row.state),
                row.changed_at,
                names.get(row.changed_by) if row.changed_by else None,
            )
        )
    return states


async def may_set_availability(
    session: AsyncSession, setter: GroupActor, user_id: uuid.UUID, *, manages_people: bool
) -> bool:
    """Yourself; anyone with `users.manage`; or a team lead of a group the person is in.

    D-152: leading the group is not enough on its own; the lead holds `groups.manage_own`
    (the Team lead role), or `groups.manage` for every group.
    """
    if setter.user_id == user_id or manages_people:
        return True
    groups = (await memberships(session, user_id)).group_ids
    for group_id in groups:
        if await may_manage_group(session, setter, group_id):
            return True
    return False


async def set_availability(
    session: AsyncSession,
    user_id: uuid.UUID,
    state: Availability,
    source: Source = "ui",
) -> Availability:
    """Set someone Available or Away (REQ-ASG-006): themselves, their group lead or an admin.

    Each change is a line in the person's availability history (who, when, from what).
    """
    context = session.info[SESSION_TENANT_KEY]
    now = datetime.now(UTC)
    before = (await availability(session, [user_id]))[user_id]
    await session.execute(
        insert(TechnicianAvailability)
        .values(
            tenant_id=context.tenant_id,
            user_id=user_id,
            state=state.value,
            changed_at=now,
            changed_by=context.user_id,
        )
        .on_conflict_do_update(
            index_elements=[TechnicianAvailability.tenant_id, TechnicianAvailability.user_id],
            set_={"state": state.value, "changed_at": now, "changed_by": context.user_id},
        )
    )
    if before != state:
        saves = await count_saves(session, AVAILABILITY_RECORD_TYPE, user_id)
        await record_changes(
            session,
            record_type=AVAILABILITY_RECORD_TYPE,
            record_id=user_id,
            version=saves + 1,
            kind="updated",
            changes=[Change("state", before.value, state.value)],
            source=source,
        )
    await record_event(
        session,
        AvailabilityChanged(user_id=user_id, state=state.value),
        aggregate_id=user_id,
    )
    return state


async def availability_history(
    session: AsyncSession, user_id: uuid.UUID, limit: int = 20
) -> list[AvailabilityState]:
    """The person's availability changes, newest first: the state set, by whom, when."""
    entries, _ = await history_page(session, AVAILABILITY_RECORD_TYPE, user_id, limit=limit)
    actors = [uuid.UUID(e.actor_id) for e in entries if e.actor_id]
    names = await _named(session, actors)
    return [
        AvailabilityState(
            Availability(str(change.new)),
            entry.occurred_at,
            names.get(uuid.UUID(entry.actor_id)) if entry.actor_id else None,
        )
        for entry in entries
        for change in entry.changes
        if change.field == "state"
    ]


@dataclass(frozen=True)
class AssignmentResult:
    """What auto-assignment did, for the record's history and the log."""

    choice: AssignmentChoice
    group_id: uuid.UUID
    # REQ-ASG-015 AC1: every member looked at and why (IDs and counts only), and the cap.
    candidates: tuple[CandidateCheck, ...] = ()
    load_cap: int | None = None


# REQ-ASG-015: who auto-assignment considered, shown to automation admins only (the coordinator).
WHO_CONSIDERED = frozenset({"candidates", "load_cap", "loads"})


def shown_detail(detail: Mapping[str, Any], *, considered: bool) -> dict[str, Any]:
    """A run's (or history ref's) detail as this reader sees it: no candidates unless allowed."""
    return (
        dict(detail) if considered else {k: v for k, v in detail.items() if k not in WHO_CONSIDERED}
    )


def candidates_json(result: AssignmentResult) -> list[dict[str, Any]]:
    """The candidates as stored with the decision (history and the run log): no names."""
    return [
        {"user_id": c.user_id, "outcome": c.outcome, "load": c.load, "open_count": c.open_count}
        for c in result.candidates
    ]


def _skipped(
    settings: AssignmentSettings | None,
    record_type: str,
    moment: Literal["create", "move"],
    *,
    has_technician: bool,
) -> str | None:
    """Why auto-assignment does not apply here (None: it does). One check for a save and a test."""
    if settings is None or not settings.enabled:
        return "assignment_off"
    if settings.record_types and record_type not in settings.record_types:
        return "not_for_type"
    if (moment == "create" and not settings.on_create) or (
        moment == "move" and not settings.on_move
    ):
        return "not_at_this_moment"
    if has_technician and settings.unassigned_only:
        return "already_assigned"
    return None


async def _candidates(
    session: AsyncSession,
    settings: AssignmentSettings,
    group_id: uuid.UUID,
    members: MembersProvider,
) -> list[Candidate]:
    """The group's members as the choice sees them (reads only: a save and a test share it)."""
    people = list(await members(settings.count_paused))
    states = await availability(session, [m.user_id for m in people])
    turns = dict(
        (
            await session.execute(
                select(AssignmentTurn.user_id, AssignmentTurn.last_assigned_at).where(
                    AssignmentTurn.group_id == group_id
                )
            )
        ).all()
    )
    return [
        Candidate(
            user_id=str(m.user_id),
            available=states[m.user_id] == Availability.AVAILABLE,
            load=weighted_load(m.open_priorities),
            open_count=len(m.open_priorities),
            last_assigned_at=turns.get(m.user_id),
        )
        for m in people
    ]


@dataclass(frozen=True)
class AssignmentPreview:
    """What auto-assignment would do now (REQ-ASG-015 AC2); nothing was written."""

    skipped: str | None  # why it would not run; None: `result` says who
    result: AssignmentResult | None


async def preview(  # noqa: PLR0913 - the sample record, its group and who may work it
    session: AsyncSession,
    *,
    record_type: str,
    group_id: uuid.UUID,
    moment: Literal["create", "move"],
    has_technician: bool,
    members: MembersProvider,
) -> AssignmentPreview:
    """The same gates, candidates and `choose` as a save, with no lock, turn, event or log row."""
    settings: AssignmentSettings | None = await session.scalar(
        select(AssignmentSettings).where(AssignmentSettings.group_id == group_id)
    )
    skipped = _skipped(settings, record_type, moment, has_technician=has_technician)
    if skipped is not None or settings is None:
        return AssignmentPreview(skipped, None)
    candidates = await _candidates(session, settings, group_id, members)
    trace: list[CandidateCheck] = []
    choice = choose(
        AssignMethod(settings.method), candidates, load_cap=settings.load_cap, trace=trace
    )
    return AssignmentPreview(
        None, AssignmentResult(choice, group_id, tuple(trace), settings.load_cap)
    )


async def auto_assign(  # noqa: PLR0913 - the record, the group, the moment and who may work it
    session: AsyncSession,
    *,
    record_type: str,
    record_id: uuid.UUID,
    group_id: uuid.UUID,
    moment: Literal["create", "move"],
    has_technician: bool,
    members: MembersProvider,
) -> AssignmentResult | None:
    """Pick a technician inside `group_id` only (REQ-ASG-002 AC5), or None when it does not apply.

    "Nobody available" or "all at the cap" leaves the record in the group queue and says so
    (event and log): never a silent skip (REQ-ASG-011).
    """
    settings: AssignmentSettings | None = await session.scalar(
        select(AssignmentSettings)
        .where(AssignmentSettings.group_id == group_id)
        .with_for_update()  # one choice at a time per group: distinct turns under bursts
    )
    if (
        _skipped(settings, record_type, moment, has_technician=has_technician) is not None
        or settings is None
    ):
        return None
    candidates = await _candidates(session, settings, group_id, members)
    trace: list[CandidateCheck] = []
    choice = choose(
        AssignMethod(settings.method), candidates, load_cap=settings.load_cap, trace=trace
    )
    result = AssignmentResult(choice, group_id, tuple(trace), settings.load_cap)
    context = session.info[SESSION_TENANT_KEY]
    if choice.user_id is not None:
        now = datetime.now(UTC)
        await session.execute(
            insert(AssignmentTurn)
            .values(
                tenant_id=context.tenant_id,
                group_id=group_id,
                user_id=uuid.UUID(choice.user_id),
                last_assigned_at=now,
            )
            .on_conflict_do_update(
                index_elements=[
                    AssignmentTurn.tenant_id,
                    AssignmentTurn.group_id,
                    AssignmentTurn.user_id,
                ],
                set_={"last_assigned_at": now},
            )
        )
    else:
        await record_event(
            session,
            AssignmentWaiting(
                record_type=record_type,
                record_id=record_id,
                group_id=group_id,
                reason=choice.reason,  # type: ignore[arg-type]  # one of the Literal's values
            ),
            aggregate_id=record_id,
        )
    session.add(
        AutomationRun(
            tenant_id=context.tenant_id,
            record_type=record_type,
            record_id=record_id,
            kind="assignment",
            automation_id=group_id,
            automation_name=None,
            outcome=choice.reason,
            detail={
                "method": choice.method.value,
                "loads": choice.loads,
                "moment": moment,
                # REQ-ASG-015 AC1: also when nobody was picked (person IDs and counts only).
                "candidates": candidates_json(result),
                "load_cap": settings.load_cap,
            },
        )
    )
    await session.flush()
    return result
