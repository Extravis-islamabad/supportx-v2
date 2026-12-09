"""Applying SLAs to records and running their clocks (WP-025 session 2; wp-025-plan.md §3.4).

The owning module calls `on_change` inside every save of a record with SLAs, with a snapshot of
the record before (None on create) and after the save. In the same transaction this:

- picks the policy (the first enabled one whose conditions match, else the default) on create,
  and again when a field a condition may name changed (D-115 D7: otherwise a record keeps the
  targets it started with, even when an admin edits the policy later);
- starts, retargets, pauses, resumes, meets, stops and reopens the target clocks
  (`domain/policy.py` does the arithmetic) and keeps every pause with its business seconds;
- writes the outbox events, and returns what to stamp on the record (`SlaStamp`).

Session 3: a clock already past its due moment when it is stored is breached (at its due
moment, or now with reason `target_changed` after a recalculation), and each open clock's
escalation levels are scheduled as `sla_escalation_runs` (`_schedule`). Warnings, breaches and
levels that fall due later are fired by `timers.fire`, woken by Temporal or the safety net.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import SESSION_TENANT_KEY
from app.core.errors import Conflict, NotFound
from app.modules import organization
from app.modules.sla.domain import policy as clocks
from app.modules.sla.domain.calendar import Calendar
from app.modules.sla.domain.escalation import Level, RunState, level_moment, level_of
from app.modules.sla.domain.policy import (
    CalendarSource,
    MetHow,
    PriorityRule,
    ReopenRule,
    TargetClock,
    TargetKind,
    TargetRow,
    TargetState,
    match_for_site,
    target_seconds,
    targets_for,
)
from app.modules.sla.domain.setup import SystemCalendar
from app.modules.sla.events import (
    SlaApplied,
    SlaBreached,
    SlaMet,
    SlaPaused,
    SlaRecalculated,
    SlaResumed,
    SlaSetByHand,
    SlaStopped,
)
from app.modules.sla.infra.models import (
    SlaApplication,
    SlaEscalationRun,
    SlaPause,
    SlaPolicy,
    SlaTarget,
)
from app.modules.sla.service import sites
from app.modules.sla.service.calendars import calendar_for_maths, system_calendar_id
from app.modules.sla.service.policies import (
    levels_of,
    policies_of,
    rules_of,
    settings_of,
    target_rows,
    targets_of,
)
from app.modules.sla.service.registry import (
    FIRST_RESPONDED_AT,
    GROUP,
    LAST_PUBLIC_UPDATE_AT,
    PRIORITY,
    SITE,
    STATUS,
    STATUS_CATEGORY,
    SlaRecordType,
    Snapshot,
    record_type,
)
from app.shared.api.filter_eval import evaluate
from app.shared.events import record_event
from app.shared.ids import new_id

# Status categories (the owning module's lifecycle; §3.4 reads only these codes).
OPEN, PAUSED, RESOLVED, CLOSED, CANCELED = "open", "paused", "resolved", "closed", "canceled"
# Said by a record type whose record waits on an approval (REQ-SLA-017), in its snapshot.
APPROVAL_PENDING = "approval_pending"
DONE = frozenset({RESOLVED, CLOSED, CANCELED})

# REQ-SLA-006: when an update cadence's first window opens. The spec does not say; this is
# PENDING Haider (item 78, the coordinator 2026-12-09): "applied" (recommended) opens it when
# the SLA applies, at creation; "first_response" would open it at the first public response.
APPLIED, AT_FIRST_RESPONSE = "applied", "first_response"
UPDATE_FIRST_WINDOW = APPLIED


def _not_yet(kind: TargetKind, after: Snapshot) -> bool:
    """A target the policy has but that does not start when it applies."""
    if kind is TargetKind.FIRST_RESPONSE:
        return bool(after.get(FIRST_RESPONDED_AT))  # answered before any SLA applied
    # Item 78 (b): the update cadence's first window would open at the first public response.
    return (
        kind is TargetKind.UPDATE
        and UPDATE_FIRST_WINDOW == AT_FIRST_RESPONSE
        and not after.get(FIRST_RESPONDED_AT)
    )


def _pauses(kind: TargetKind, pausing: list[str]) -> bool:
    """Whether an on-hold status pauses this target (condition 1 of REQ-SLA-006's approval).

    The update cadence pauses with the record's SLA clock: when the policy pauses its
    resolution target (or names `update` itself).
    """
    if kind is TargetKind.UPDATE:
        return kind.value in pausing or TargetKind.RESOLUTION.value in pausing
    return kind.value in pausing


@dataclass(frozen=True)
class SlaStamp:
    """What the owning module stores on the record (list fields, filters and the panel)."""

    sla_policy_id: uuid.UUID | None
    first_response_due_at: datetime | None
    resolution_due_at: datetime | None
    # Each target's state as lists show it ("warning": running past the warning point) and
    # whether it was ever breached (REQ-SLA-019 AC2, REQ-SLA-020 AC4).
    first_response_sla_state: str | None = None
    resolution_sla_state: str | None = None
    first_response_breached: bool = False
    resolution_breached: bool = False
    # REQ-SLA-018 (0230): the business time the resolution target (else response) spent paused.
    sla_paused_seconds: int = 0
    # REQ-SLA-006 (0241): the update cadence's current window, and whether any was missed.
    update_due_at: datetime | None = None
    update_sla_state: str | None = None
    update_breached: bool = False

    def columns(self) -> dict[str, Any]:
        """As record columns."""
        return {
            "sla_policy_id": self.sla_policy_id,
            "first_response_due_at": self.first_response_due_at,
            "resolution_due_at": self.resolution_due_at,
            "first_response_sla_state": self.first_response_sla_state,
            "resolution_sla_state": self.resolution_sla_state,
            "first_response_breached": self.first_response_breached,
            "resolution_breached": self.resolution_breached,
            "sla_paused_seconds": self.sla_paused_seconds,
            "update_due_at": self.update_due_at,
            "update_sla_state": self.update_sla_state,
            "update_breached": self.update_breached,
        }


@dataclass
class _Clock:
    """One stored target clock and its state now (`row` None: a new round to insert)."""

    row: SlaTarget | None
    calendar_id: uuid.UUID
    clock: TargetClock
    round: int = 1
    events: tuple[str, ...] = ()
    warned_at: datetime | None = None
    breach_reason: str | None = None
    # REQ-SLA-006 AC3: an update window missed in an earlier round still counts as breached.
    earlier_breach: bool = False

    @property
    def shown_state(self) -> str:
        """The state lists show: a running clock past its warning point is "warning"."""
        state = self.clock.state
        if state is TargetState.RUNNING and self.warned_at is not None:
            return "warning"
        return state.value


def _from_row(row: SlaTarget) -> TargetClock:
    return TargetClock(
        kind=TargetKind(row.kind),
        target=row.target_seconds,
        used=row.used_seconds,
        state=TargetState(row.state),
        running_since=row.running_since,
        due_at=row.due_at,
        met_at=row.met_at,
        met_how=MetHow(row.met_how) if row.met_how else None,
        breached_at=row.breached_at,
        manual_due_at=row.manual_due_at,
        paused_seconds=row.paused_seconds,
        paused_since=row.paused_since,
    )


def _breach_seconds(clock: TargetClock) -> int | None:
    """How long past due a breached clock was met or stopped (REQ-SLA-020 AC2); else None."""
    if clock.breached_at is None or clock.due_at is None:
        return None
    end = clock.met_at if clock.state is TargetState.MET else None
    if end is None:
        return None
    return max(int((end - clock.due_at).total_seconds()), 0)


def _columns(clock: TargetClock, warning_at: datetime | None) -> dict[str, Any]:
    return {
        "breached_at": clock.breached_at,
        "breach_seconds": _breach_seconds(clock),
        "target_seconds": clock.target,
        "used_seconds": clock.used,
        "state": clock.state.value,
        "running_since": clock.running_since,
        "due_at": clock.due_at,
        "warning_at": warning_at,
        "met_at": clock.met_at,
        "met_how": clock.met_how.value if clock.met_how else None,
        "paused_seconds": clock.paused_seconds,
        "paused_since": clock.paused_since,
        "manual_due_at": clock.manual_due_at,
    }


def warning_moment(clock: TargetClock, calendar: Calendar, percent: int) -> datetime | None:
    """When a running clock reaches the warning point (None when paused, done or already past)."""
    if clock.state is not TargetState.RUNNING or clock.running_since is None:
        return None
    if clock.manual_due_at is not None:
        return None  # a date set by hand has no business-time share to measure
    left = clock.target * percent // 100 - clock.used
    return calendar.add(clock.running_since, left) if left > 0 else None


def _past_warning_point(clock: TargetClock, percent: int) -> bool:
    """A running or paused clock that has already used its warning share (no hand-set date)."""
    return (
        clock.state in {TargetState.RUNNING, TargetState.PAUSED}
        and clock.manual_due_at is None
        and clock.used >= clock.target * percent // 100
    )


def _warning_after_change(
    entry: _Clock, calendar: Calendar, percent: int, now: datetime
) -> datetime | None:
    """The warning moment to store after a change; clears `warned_at` when it can come again."""
    warning_at = warning_moment(entry.clock, calendar, percent)
    if _past_warning_point(entry.clock, percent):
        # A pause or resume past the point: a warning given stays given (lists keep showing
        # "warning", and no second one is sent); one not given yet comes once, from the timer.
        if entry.warned_at is None and entry.clock.state is TargetState.RUNNING:
            return now
        return warning_at
    if warning_at is None or warning_at > now:
        entry.warned_at = None  # the warning point moved ahead (or went): it can come again
    return warning_at


class _Run:
    """One `on_change` call: its caches and what it wrote."""

    def __init__(  # noqa: PLR0913, PLR0917 - the call's context, explicit
        self,
        session: AsyncSession,
        rtype: SlaRecordType,
        record_id: uuid.UUID,
        after: Snapshot,
        now: datetime,
        actor: uuid.UUID | None,
    ) -> None:
        self.session = session
        self.rtype = rtype
        self.record_id = record_id
        self.after = after
        self.now = now
        self.actor = actor
        self.calendars: dict[uuid.UUID, Calendar] = {}
        self.levels: list[Level] = []
        # REQ-SLA-006: update windows met in this save, stored beside the round that follows.
        self.retired: list[tuple[TargetKind, _Clock]] = []

    async def calendar(self, calendar_id: uuid.UUID) -> Calendar:
        if calendar_id not in self.calendars:
            self.calendars[calendar_id] = await calendar_for_maths(self.session, calendar_id)
        return self.calendars[calendar_id]

    async def calendar_id(self, row: TargetRow) -> uuid.UUID:
        """REQ-SLA-013: the row's calendar source; a site or group without one, the default."""
        if row.source is CalendarSource.AROUND_THE_CLOCK:
            return await system_calendar_id(self.session, SystemCalendar.AROUND_THE_CLOCK)
        if row.source is CalendarSource.FIXED and row.fixed_calendar_id is not None:
            return row.fixed_calendar_id
        site, group = await organization.unit_calendars(
            self.session, self.after.get(SITE), self.after.get(GROUP)
        )
        chosen = group if row.source is CalendarSource.GROUP and group else site
        return chosen or await system_calendar_id(self.session, SystemCalendar.OPERATING_HOURS)


async def current_clocks(
    session: AsyncSession, record_id: uuid.UUID, *, lock: bool = False
) -> tuple[SlaApplication | None, dict[TargetKind, _Clock]]:
    """The record's current application and the latest round of each target clock."""
    application = await session.scalar(
        select(SlaApplication).where(
            SlaApplication.record_id == record_id, SlaApplication.current.is_(True)
        )
    )
    query = select(SlaTarget).where(SlaTarget.record_id == record_id).order_by(SlaTarget.round)
    # The waker and a save can meet on one record: whoever comes second waits and re-reads.
    rows = await session.scalars(query.with_for_update() if lock else query)
    latest: dict[TargetKind, _Clock] = {}
    for row in rows:  # the last round of each kind wins
        kind = TargetKind(row.kind)
        before = latest.get(kind)
        latest[kind] = _Clock(
            row=row,
            calendar_id=row.calendar_id or uuid.UUID(int=0),
            clock=_from_row(row),
            round=row.round,
            warned_at=row.warned_at,
            breach_reason=row.breach_reason,
            earlier_breach=before is not None
            and (before.earlier_breach or before.clock.breached_at is not None),
        )
    return application, latest


def levels_in(application: SlaApplication | None) -> list[Level]:
    """The escalation levels the record started with (D-115 D7: its snapshot)."""
    if application is None:
        return []
    return [level_of(item) for item in application.snapshot.get("levels", [])]


def _condition_fields_changed(rtype: SlaRecordType, before: Snapshot, after: Snapshot) -> bool:
    return any(before.get(name) != after.get(name) for name in rtype.fields.fields)


def _site_of(record: Any) -> uuid.UUID | None:  # noqa: ANN401 - the snapshot
    value = record.get("site_id") if isinstance(record, Mapping) else None
    return value if isinstance(value, uuid.UUID) else (uuid.UUID(str(value)) if value else None)


@dataclass(frozen=True)
class _Choice:
    policy: SlaPolicy | None
    rows: list[TargetRow]
    levels: list[Level]
    chosen_by: str | None  # REQ-SLA-008: catalog_item, conditions or default


async def _choose(run: _Run, code: str) -> _Choice:
    policies = await policies_of(run.session, code)

    def matcher(policy: SlaPolicy) -> Any:  # noqa: ANN401 - the domain's Condition
        if policy.conditions is None:
            return lambda _record: True
        tree = policy.conditions
        return lambda record: evaluate(tree, run.rtype.fields, record, now=run.now)

    named = run.rtype.preferred_policy(run.after) if run.rtype.preferred_policy else None
    item = next((p for p in policies if p.id == named and p.enabled), None) if named else None
    settings = await settings_of(run.session, code)
    row, chosen_by = item, "catalog_item"
    if item is None or not settings.item_policy_wins:
        # REQ-SLA-007: the record's site's own policies first, when the site has its own.
        site = _site_of(run.after)
        matched = match_for_site(
            rules_of(policies, matcher),
            run.after,
            site,
            site_first=await sites.has_own(run.session, site),
        )
        found = next((p for p in policies if matched and p.id == matched.id), None)
        if found is not None and not found.fallback:
            # REQ-SLA-008 AC2: under "conditions win", a matching condition beats the item's.
            row, chosen_by = found, "conditions"
        elif item is None:
            row, chosen_by = found, "default"
    if row is None:  # pragma: no cover - ensure_defaults always makes the fallback
        return _Choice(None, [], [], None)
    rows = target_rows((await targets_of(run.session, [row.id]))[row.id])
    if run.rtype.target_dates_only and not settings.full_sla:
        rows = [r for r in rows if r.kind == TargetKind.RESOLUTION]  # D-140 Q3: dates only
    return _Choice(row, rows, (await levels_of(run.session, [row.id]))[row.id], chosen_by)


def _rows_snapshot(rows: list[TargetRow]) -> list[dict[str, Any]]:
    return [
        {
            "kind": r.kind.value,
            "priority": r.priority,
            "amount": r.amount,
            "unit": r.unit.value,
            "source": r.source.value,
            "fixed_calendar_id": str(r.fixed_calendar_id) if r.fixed_calendar_id else None,
        }
        for r in rows
    ]


def _rows_of(snapshot: Mapping[str, Any]) -> list[TargetRow]:
    return [
        TargetRow(
            kind=TargetKind(r["kind"]),
            priority=r["priority"],
            amount=r["amount"],
            unit=clocks.TargetUnit(r["unit"]),
            source=CalendarSource(r["source"]),
            fixed_calendar_id=uuid.UUID(r["fixed_calendar_id"]) if r["fixed_calendar_id"] else None,
        )
        for r in snapshot.get("targets", [])
    ]


async def _apply(  # noqa: PLR0913, PLR0917 - one policy decision, every kind in turn
    run: _Run,
    code: str,
    application: SlaApplication | None,
    current: dict[TargetKind, _Clock],
    rule: PriorityRule,
    reason: str,
) -> tuple[SlaApplication, list[str]]:
    """Choose the policy; start or retarget each kind; stop kinds the new targets drop."""
    choice = await _choose(run, code)
    policy, rows, levels = choice.policy, choice.rows, choice.levels
    priority = run.after.get(PRIORITY)
    if application is not None and policy is not None:
        same = application.policy_id == policy.id and application.snapshot.get("priority") == (
            priority
        )
        if same and not (reason == REAPPLIED and application.policy_version != policy.version):
            return application, []
    changed: list[str] = []
    chosen = targets_for(rows, priority)
    for kind in TargetKind:
        row = chosen.get(kind)
        existing = current.get(kind)
        if row is None:
            if existing is not None and existing.clock.open:
                calendar = await run.calendar(existing.calendar_id)
                existing.clock = clocks.stop(existing.clock, run.now, calendar)
                existing.events += ("stopped",)
            continue
        calendar_id = await run.calendar_id(row)
        calendar = await run.calendar(calendar_id)
        seconds = target_seconds(row, calendar)
        if existing is None:
            if _not_yet(kind, run.after):
                continue
            current[kind] = _Clock(
                row=None,
                calendar_id=calendar_id,
                clock=clocks.start(kind, seconds, run.now, calendar),
            )
            changed.append(kind.value)
        elif existing.clock.open:
            existing.calendar_id = calendar_id
            existing.clock = clocks.retarget(
                existing.clock,
                seconds,
                run.now,
                calendar,
                rule,
                application.applied_at if application else run.now,
            )
            existing.events += ("recalculated",)
            changed.append(kind.value)
    if application is not None:
        application.current = False
    await run.session.flush()
    fresh = SlaApplication(
        id=new_id(),
        tenant_id=run.session.info[SESSION_TENANT_KEY].tenant_id,
        record_type=code,
        record_id=run.record_id,
        policy_id=policy.id if policy else None,
        policy_version=policy.version if policy else None,
        reason=reason,
        chosen_by=choice.chosen_by,
        snapshot={
            "priority": priority,
            "targets": _rows_snapshot(rows),
            "levels": [level.as_json() for level in levels],
        },
        applied_at=run.now,
        current=True,
        created_by=run.actor,
        updated_by=run.actor,
    )
    run.session.add(fresh)
    return fresh, changed


async def _status(  # noqa: PLR0913 - the move and the policy's rules, explicit
    run: _Run,
    current: dict[TargetKind, _Clock],
    pausing: list[str],
    reopen_rule: ReopenRule,
    *,
    old: str | None,
    new: str,
) -> None:
    """§3.4: what a move between status categories does to each clock."""
    for kind, found in list(current.items()):
        entry = found
        calendar = await run.calendar(entry.calendar_id)
        clock = entry.clock
        if new in DONE and old not in DONE:
            # REQ-SLA-006 (condition 2): no update window runs on a finished record; it stops,
            # never "met" by the resolution.
            if new == RESOLVED and kind is not TargetKind.UPDATE:
                how = MetHow.AT_RESOLUTION if kind is TargetKind.FIRST_RESPONSE else None
                met = clocks.meet(clock, run.now, calendar, how=how)
                entry.events += ("met",) if met is not clock else ()
                clock = met
            stopped = clocks.stop(clock, run.now, calendar)
            entry.events += ("stopped",) if stopped is not clock else ()
            clock = stopped
        elif old in DONE and new not in DONE and kind is TargetKind.UPDATE:
            # Condition 2: a reopened record starts a fresh window (whatever the reopen rule).
            current[kind] = _Clock(
                row=None,
                calendar_id=entry.calendar_id,
                clock=clocks.start(kind, clock.target, run.now, calendar),
                round=entry.round + 1,
                events=("recalculated",),
                earlier_breach=entry.earlier_breach or clock.breached_at is not None,
            )
            entry = current[kind]
            clock = entry.clock
        elif old in DONE and new not in DONE and kind is TargetKind.RESOLUTION:
            if reopen_rule is ReopenRule.RESTART:
                current[kind] = _Clock(
                    row=None,
                    calendar_id=entry.calendar_id,
                    clock=clocks.start(kind, clock.target, run.now, calendar),
                    round=entry.round + 1,
                    events=("recalculated",),
                )
                entry = current[kind]
                clock = entry.clock
            else:
                clock = clocks.reopen(clock, run.now, calendar, reopen_rule, clock.target)
                entry.events += ("recalculated",)
        if _pauses(kind, pausing):
            if new == PAUSED and clock.state is not TargetState.PAUSED and clock.open:
                clock = clocks.pause(clock, run.now, calendar)
                entry.events += ("paused",)
            elif new != PAUSED and clock.state is TargetState.PAUSED and new not in DONE:
                clock = clocks.resume(clock, run.now, calendar)
                entry.events += ("resumed",)
        entry.clock = clock


async def _store(run: _Run, code: str, current: dict[TargetKind, _Clock], percent: int) -> None:
    """Write each changed clock, open and close its pauses, and record the events."""
    tenant = run.session.info[SESSION_TENANT_KEY].tenant_id
    status = run.after.get(STATUS)
    for kind, entry in [*run.retired, *current.items()]:
        if not entry.events and entry.row is not None:
            continue
        calendar = await run.calendar(entry.calendar_id)
        breach_if_overdue(entry, run.now)
        warning_at = _warning_after_change(entry, calendar, percent, run.now)
        values = _columns(entry.clock, warning_at) | {
            "warned_at": entry.warned_at,
            "breach_reason": entry.breach_reason,
        }
        if entry.row is None:
            row = SlaTarget(
                id=new_id(),
                tenant_id=tenant,
                record_type=code,
                record_id=run.record_id,
                kind=kind.value,
                round=entry.round,
                calendar_id=entry.calendar_id,
                created_by=run.actor,
                updated_by=run.actor,
                **values,
            )
            run.session.add(row)
            await run.session.flush()
            entry.row = row
        else:
            await run.session.execute(
                update(SlaTarget)
                .where(SlaTarget.id == entry.row.id)
                .values(
                    **values,
                    calendar_id=entry.calendar_id,
                    version=SlaTarget.version + 1,
                    updated_by=run.actor,
                )
            )
        target_id = entry.row.id
        if "paused" in entry.events:
            run.session.add(
                SlaPause(
                    id=new_id(),
                    tenant_id=tenant,
                    target_id=target_id,
                    started_at=run.now,
                    cause=str(status) if status else None,
                    person_id=run.actor,
                )
            )
        if "resumed" in entry.events or ("stopped" in entry.events or "met" in entry.events):
            await _close_pause(run, target_id, calendar)
        await schedule_levels(
            run.session, entry, calendar, [lv for lv in run.levels if lv.kind is kind], percent
        )
    await run.session.flush()
    for kind, entry in [*run.retired, *current.items()]:
        for name in dict.fromkeys(entry.events):
            await record_event(
                run.session,
                _EVENTS[name](record_type=code, record_id=run.record_id, kind=kind.value),
                aggregate_id=run.record_id,
                aggregate_version=None,
            )


def breach_if_overdue(entry: _Clock, now: datetime) -> None:
    """A running clock already past due when stored is breached (REQ-SLA-020, §3.4).

    After a recalculation the new due moment may lie in the past: breached now, with reason
    `target_changed`. Otherwise the due moment simply passed before the waker came: breached at
    the due moment, `time_passed` (`timers.fire` does the same).
    """
    clock = entry.clock
    if clock.state is not TargetState.RUNNING or not clocks.overdue(clock, now):
        return
    if clock.due_at is None:  # pragma: no cover - overdue() needs a due moment
        return
    changed = "recalculated" in entry.events
    entry.clock = clocks.breach(clock, now if changed else clock.due_at)
    entry.breach_reason = "target_changed" if changed else "time_passed"
    entry.events += ("breached",)


async def schedule_levels(
    session: AsyncSession,
    entry: _Clock,
    calendar: Calendar,
    levels: list[Level],
    percent: int,
) -> None:
    """Keep the clock's escalation runs in step with it (REQ-SLA-025).

    Waiting runs move with the clock: held (no moment) while paused, cancelled once it is met or
    stopped, or when the record's levels no longer include them. A run that ran stays as it is.
    """
    if entry.row is None:  # pragma: no cover - stored before scheduling
        return
    tenant = session.info[SESSION_TENANT_KEY].tenant_id
    runs = {
        r.level_key: r
        for r in await session.scalars(
            select(SlaEscalationRun).where(SlaEscalationRun.target_id == entry.row.id)
        )
    }
    wanted = {level.key: level for level in levels}
    done = not entry.clock.open
    for key, run in runs.items():
        if run.state == RunState.WAITING and (done or key not in wanted):
            run.state = RunState.CANCELLED.value
            run.due_at = None
            run.version += 1
    if done:
        return
    for key, level in wanted.items():
        moment = level_moment(level, entry.clock, calendar, percent)
        existing = runs.get(key)
        if existing is None:
            session.add(
                SlaEscalationRun(
                    id=new_id(),
                    tenant_id=tenant,
                    target_id=entry.row.id,
                    level_key=key,
                    position=level.position,
                    level=level.as_json(),
                    due_at=moment,
                    state=RunState.WAITING.value,
                )
            )
        elif existing.state == RunState.WAITING and existing.due_at != moment:
            existing.due_at = moment
            existing.version += 1


async def _close_pause(run: _Run, target_id: uuid.UUID, calendar: Calendar) -> None:
    open_pause = await run.session.scalar(
        select(SlaPause).where(SlaPause.target_id == target_id, SlaPause.ended_at.is_(None))
    )
    if open_pause is None:
        return
    open_pause.ended_at = run.now
    open_pause.business_seconds = calendar.between(open_pause.started_at, run.now)
    open_pause.calendar_seconds = int((run.now - open_pause.started_at).total_seconds())


_EVENTS: dict[str, Any] = {
    "paused": SlaPaused,
    "resumed": SlaResumed,
    "met": SlaMet,
    "stopped": SlaStopped,
    "recalculated": SlaRecalculated,
    "set_by_hand": SlaSetByHand,
    "breached": SlaBreached,
}


def stamp_of(application: SlaApplication | None, current: dict[TargetKind, _Clock]) -> SlaStamp:
    """What the owning module stores on the record, from its clocks now."""

    def due(kind: TargetKind) -> datetime | None:
        entry = current.get(kind)
        return entry.clock.due_at if entry else None

    def state(kind: TargetKind) -> str | None:
        entry = current.get(kind)
        return entry.shown_state if entry else None

    def paused() -> int:
        entry = current.get(TargetKind.RESOLUTION) or current.get(TargetKind.FIRST_RESPONSE)
        return int(entry.clock.paused_seconds) if entry else 0

    def breached(kind: TargetKind) -> bool:
        entry = current.get(kind)
        return entry is not None and entry.clock.breached_at is not None

    def ever_breached(kind: TargetKind) -> bool:
        """REQ-SLA-006 AC3: any update window missed, in this round or an earlier one."""
        entry = current.get(kind)
        return entry is not None and (entry.earlier_breach or entry.clock.breached_at is not None)

    return SlaStamp(
        # A policy without a target for the record's priority is no SLA (REQ-INC-011 AC2).
        sla_policy_id=application.policy_id if application and current else None,
        first_response_due_at=due(TargetKind.FIRST_RESPONSE),
        resolution_due_at=due(TargetKind.RESOLUTION),
        first_response_sla_state=state(TargetKind.FIRST_RESPONSE),
        resolution_sla_state=state(TargetKind.RESOLUTION),
        first_response_breached=breached(TargetKind.FIRST_RESPONSE),
        resolution_breached=breached(TargetKind.RESOLUTION),
        sla_paused_seconds=paused(),
        update_due_at=due(TargetKind.UPDATE),
        update_sla_state=state(TargetKind.UPDATE),
        update_breached=ever_breached(TargetKind.UPDATE),
    )


REAPPLIED = "policy_changed"  # REQ-SLA-031: the admin re-applied the policy's new version


def _reason(
    rtype: SlaRecordType,
    application: SlaApplication | None,
    before: Snapshot | None,
    after: Snapshot,
) -> str | None:
    """Why the policy is chosen (again) in this save, or None when it stays."""
    if application is None:
        return "created"
    if before is None or not _condition_fields_changed(rtype, before, after):
        return None
    return (
        "priority_changed" if before.get(PRIORITY) != after.get(PRIORITY) else "condition_changed"
    )


async def on_change(  # noqa: PLR0913 - the save, explicit
    session: AsyncSession,
    code: str,
    record_id: uuid.UUID,
    before: Snapshot | None,
    after: Snapshot,
    *,
    now: datetime,
    actor: uuid.UUID | None = None,
    reapply: bool = False,
) -> SlaStamp:
    """Apply and run the record's SLA for one save; returns the columns to stamp on it.

    `reapply` (REQ-SLA-031 AC2): the policy is chosen again although nothing changed, so an open
    record takes its policy's new version, recalculated from its start.
    """
    rtype = record_type(code)
    if rtype is None:
        raise NotFound(code="sla_record_type_not_found", params={"record_type": code})
    actor = actor or session.info[SESSION_TENANT_KEY].user_id
    run = _Run(session, rtype, record_id, after, now, actor)
    settings = await settings_of(session, code)
    application, current = await current_clocks(session, record_id, lock=True)
    old_category = before.get(STATUS_CATEGORY) if before is not None else None
    new_category = str(after.get(STATUS_CATEGORY) or OPEN)
    live = new_category not in DONE
    applied: SlaApplication | None = application
    reason = _reason(rtype, application, before, after) if live else None
    if reapply and live and application is not None:
        reason = REAPPLIED
    moved_unit = before is not None and (
        before.get(SITE) != after.get(SITE) or before.get(GROUP) != after.get(GROUP)
    )
    if reason is None and application is not None and moved_unit and live:
        await _recalendar(run, application, current)
    if reason is not None:
        rule = (
            PriorityRule.RECALCULATE
            if reason == REAPPLIED
            else PriorityRule(settings.priority_rule)
        )
        applied, changed = await _apply(run, code, application, current, rule, reason)
        if applied is not application:
            await record_event(
                session,
                SlaApplied(
                    record_type=code,
                    record_id=record_id,
                    policy_id=applied.policy_id,
                    reason=reason,
                    kinds=changed,
                ),
                aggregate_id=record_id,
                aggregate_version=None,
            )
    run.levels = levels_in(applied)
    pausing = await _pausing(session, applied)
    if await _approval_counts(session, applied):
        # REQ-SLA-017 AC3: this policy lets a pending approval count, so a pause that is only
        # the approval (the record type says `approval_pending`) is open work here.
        old_category = _counted(before, old_category)
        new_category = str(_counted(after, new_category))
    if old_category != new_category:
        await _status(
            run,
            current,
            pausing,
            ReopenRule(settings.reopen_rule),
            old=old_category,
            new=new_category,
        )
    await _public_entries(run, current, applied, pausing, before, new_category)
    await _store(run, code, current, settings.warning_percent)
    return stamp_of(applied, current)


async def _public_entries(  # noqa: PLR0913, PLR0917 - the save's state, explicit
    run: _Run,
    current: dict[TargetKind, _Clock],
    applied: SlaApplication | None,
    pausing: list[str],
    before: Snapshot | None,
    new_category: str,
) -> None:
    """A first response meets its target; a public update meets its window (REQ-SLA-006)."""
    after, now = run.after, run.now
    if before is not None and not before.get(FIRST_RESPONDED_AT) and after.get(FIRST_RESPONDED_AT):
        entry = current.get(TargetKind.FIRST_RESPONSE)
        if entry is not None and entry.clock.open:
            calendar = await run.calendar(entry.calendar_id)
            entry.clock = clocks.meet(entry.clock, now, calendar)
            entry.events += ("met",)
    if _public_update(before, after) and new_category not in DONE:
        await _next_window(run, current, applied, pausing, paused=new_category == PAUSED)


def _public_update(before: Snapshot | None, after: Snapshot) -> bool:
    """A staff member's public reply or public note in this save (REQ-SLA-006 AC2)."""
    return (
        before is not None
        and after.get(LAST_PUBLIC_UPDATE_AT) is not None
        and after.get(LAST_PUBLIC_UPDATE_AT) != before.get(LAST_PUBLIC_UPDATE_AT)
    )


async def _next_window(
    run: _Run,
    current: dict[TargetKind, _Clock],
    applied: SlaApplication | None,
    pausing: list[str],
    *,
    paused: bool,
) -> None:
    """A public update meets the open window and opens the next, on the same calendar.

    The met round is kept (stored as it is, its waiting levels cancelled); the next round's
    levels can run again. Opened while the record is on hold, it starts paused (condition 1).
    With item 78's option (b), the first public response opens the first window.
    """
    kind = TargetKind.UPDATE
    entry = current.get(kind)
    if entry is not None and entry.clock.open:
        calendar = await run.calendar(entry.calendar_id)
        met = clocks.meet(entry.clock, run.now, calendar)
        entry.clock = met
        entry.events += ("met",)
        run.retired.append((kind, entry))
        calendar_id, seconds = entry.calendar_id, met.target
        earlier = entry.earlier_breach or met.breached_at is not None
        round_ = entry.round + 1
    elif entry is None and UPDATE_FIRST_WINDOW == AT_FIRST_RESPONSE and applied is not None:
        row = targets_for(_rows_of(applied.snapshot), run.after.get(PRIORITY)).get(kind)
        if row is None:
            return
        calendar_id = await run.calendar_id(row)
        calendar = await run.calendar(calendar_id)
        seconds, earlier, round_ = target_seconds(row, calendar), False, 1
    else:
        return  # no update target here (or it was stopped): nothing to restart
    fresh = _Clock(
        row=None,
        calendar_id=calendar_id,
        clock=clocks.start(kind, seconds, run.now, calendar),
        round=round_,
        earlier_breach=earlier,
    )
    if paused and _pauses(kind, pausing):
        fresh.clock = clocks.pause(fresh.clock, run.now, calendar)
        fresh.events += ("paused",)
    current[kind] = fresh


async def _approval_counts(session: AsyncSession, applied: SlaApplication | None) -> bool:
    """Whether the applied policy says a pending approval does not pause it (REQ-SLA-017)."""
    if applied is None or applied.policy_id is None:
        return False
    pauses = await session.scalar(
        select(SlaPolicy.approval_pauses).where(SlaPolicy.id == applied.policy_id)
    )
    return pauses is False  # None: the record type's default (it pauses, as today)


def _counted(record: Mapping[str, Any] | None, category: Any) -> Any:  # noqa: ANN401 - a code
    if record is not None and record.get(APPROVAL_PENDING) and category == PAUSED:
        return OPEN
    return category


async def rebase(
    session: AsyncSession, code: str, record_id: uuid.UUID, *, now: datetime
) -> SlaStamp:
    """Set a record's open clocks right after its times were moved as a whole (dev tooling).

    The showcase seed's "freshen" step (Haider, 2026-11-10) shifts a demo record and every row
    of it, its SLA targets' start times included. Each running or breached clock then gets its
    due moment again from its start on its own calendar, and its state from `now`: due ahead,
    running (a breach stamp from the old dates is cleared); due passed, breached at the due
    moment. The warning point is computed again too. Paused, met and stopped clocks keep what
    they hold. Silent by design: no warning, breach or escalation event or notification (demo
    data is not news), and timers are not fired here; the waker reads the new moments
    (`next_wake`) and only its sweep ever fires. Returns the columns to stamp on the record.
    """
    settings = await settings_of(session, code)
    application, current = await current_clocks(session, record_id, lock=True)
    for entry in current.values():
        clock = entry.clock
        if (
            entry.row is None
            or clock.state not in {TargetState.RUNNING, TargetState.BREACHED}
            or clock.running_since is None
        ):
            continue
        calendar = await calendar_for_maths(session, entry.calendar_id)
        due = clock.manual_due_at or calendar.add(
            clock.running_since, max(clock.target - clock.used, 0)
        )
        fresh = replace(clock, state=TargetState.RUNNING, breached_at=None, due_at=due)
        reason = None
        if due <= now:
            fresh = clocks.breach(fresh, due)
            reason = "time_passed"
        warning_at = warning_moment(fresh, calendar, settings.warning_percent)
        # Past its warning point already (no moment ahead): warned from when it started.
        past_point = fresh.manual_due_at is None and (
            fresh.target * settings.warning_percent // 100 <= fresh.used
        )
        warned = None
        if fresh.state is TargetState.RUNNING:
            if warning_at is not None and warning_at <= now:
                warned = warning_at
            elif warning_at is None and past_point:
                warned = fresh.running_since
        entry.clock, entry.warned_at, entry.breach_reason = fresh, warned, reason
        await session.execute(
            update(SlaTarget)
            .where(SlaTarget.id == entry.row.id)
            .values(**_columns(fresh, warning_at), warned_at=warned, breach_reason=reason)
        )
        # Its escalation runs move with the clock; one whose moment has already passed is
        # cancelled, never fired late for demo data (lane C: the seed sends no notifications).
        await schedule_levels(
            session, entry, calendar, levels_in(application), settings.warning_percent
        )
        await session.flush()
        await session.execute(
            update(SlaEscalationRun)
            .where(
                SlaEscalationRun.target_id == entry.row.id,
                SlaEscalationRun.state == RunState.WAITING.value,
                SlaEscalationRun.due_at <= now,
            )
            .values(
                state=RunState.CANCELLED.value, due_at=None, version=SlaEscalationRun.version + 1
            )
        )
    return stamp_of(application, current)


async def set_due_by_hand(  # noqa: PLR0913 - the change and who makes it, explicit
    session: AsyncSession,
    code: str,
    record_id: uuid.UUID,
    kind: str,
    due_at: datetime | None,
    *,
    reason: str,
    now: datetime,
    actor: uuid.UUID | None = None,
) -> SlaStamp:
    """A due date set by hand, or cleared with `due_at` None (REQ-SLA-028, D-115 D11).

    The caller checks the permission. A date set by hand stays through priority and policy
    changes until cleared; clearing recalculates from the targets the record already has.
    """
    rtype = record_type(code)
    if rtype is None:
        raise NotFound(code="sla_record_type_not_found", params={"record_type": code})
    actor = actor or session.info[SESSION_TENANT_KEY].user_id
    application, current = await current_clocks(session, record_id, lock=True)
    entry = current.get(TargetKind(kind)) if kind in {k.value for k in TargetKind} else None
    if entry is None or entry.row is None:
        raise NotFound(code="sla_target_not_found", params={"kind": kind})
    if not entry.clock.open:
        raise Conflict(code="sla_target_done", params={"kind": kind})
    run = _Run(session, rtype, record_id, {}, now, actor)
    run.levels = levels_in(application)
    calendar = await run.calendar(entry.calendar_id)
    entry.clock = clocks.set_by_hand(entry.clock, due_at, calendar)
    entry.events += ("set_by_hand",)
    settings = await settings_of(session, code)
    await _store(run, code, {TargetKind(kind): entry}, settings.warning_percent)
    by_hand = due_at is not None
    await session.execute(
        update(SlaTarget)
        .where(SlaTarget.id == entry.row.id)
        .values(
            manual_by=actor if by_hand else None,
            manual_reason=reason if by_hand else None,
            manual_at=now if by_hand else None,
        )
    )
    return stamp_of(application, current)


async def _pausing(session: AsyncSession, application: SlaApplication | None) -> list[str]:
    if application is None or application.policy_id is None:
        return [k.value for k in TargetKind]
    found = await session.scalar(
        select(SlaPolicy.pausing).where(SlaPolicy.id == application.policy_id)
    )
    return list(found) if found is not None else [k.value for k in TargetKind]


async def _recalendar(
    run: _Run, application: SlaApplication, current: dict[TargetKind, _Clock]
) -> None:
    """A new site or group: open clocks whose calendar came from it move to the new calendar.

    The business time already counted stays; what is left runs on the new calendar.
    """
    rows = _rows_of(application.snapshot)
    chosen = targets_for(rows, application.snapshot.get("priority"))
    for kind, entry in current.items():
        row = chosen.get(kind)
        if row is None or not entry.clock.open:
            continue
        if row.source not in {CalendarSource.SITE, CalendarSource.GROUP}:
            continue
        calendar_id = await run.calendar_id(row)
        if calendar_id == entry.calendar_id:
            continue
        old = await run.calendar(entry.calendar_id)
        new = await run.calendar(calendar_id)
        clock = entry.clock
        if clock.state is not TargetState.PAUSED and clock.running_since is not None:
            used = clock.used + old.between(clock.running_since, run.now)
            clock = replace(clock, used=used, running_since=run.now)
            clock = clocks.set_by_hand(clock, clock.manual_due_at, new)
        entry.calendar_id = calendar_id
        entry.clock = clock
        entry.events += ("recalculated",)
