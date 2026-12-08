"""Scheduled reports by e-mail (REQ-RPT-052 to 056; D-100 D3: minimal at MVP).

- Built-in or saved reports, daily / chosen weekdays / weekly / monthly at a wall-clock time in
  a time zone, from a start date to an optional end date (domain/schedule.py).
- Recipients are users and groups of the tenant. Each recipient gets their own file, built
  with *their* permissions and in *their* language (REQ-RPT-053 AC1, REQ-DSH-045 AC2); external
  addresses are V1 (D-100 D3).
- Sent only through the mail foundation (app.shared.mail, D-089): never a second sender. When
  mail is not set up, schedules cannot be created and the form says why (REQ-RPT-055).
- Never silent (REQ-RPT-056): every run records its result on the schedule and tells the owner
  live; three failed runs in a row pause it (Appendix A). An owner who loses
  `reports.schedule` has their schedules paused at the next run (REQ-RPT-048 AC3).

Runs: a housekeeping schedule (`analytics__report_schedules`, every minute) finds due schedules
per tenant, moves their next run on and emits `analytics.report_schedule.due`; the consumers
worker builds and mails the files. A run that came due more than 24 hours before the sweep
reaches it (the licence was read-only, or the workers were down) is not mailed late: it is recorded
on the schedule as `skipped_too_late` with its due time, and the next run goes as planned
(ADR-055 §6, no burst on restore).
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from datetime import time as time_type
from html import escape
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import Database
from app.core.errors import (
    AppError,
    Conflict,
    FieldError,
    NotFound,
    PermissionDenied,
    ValidationFailed,
)
from app.core.logging import get_logger
from app.core.tenancy import TenantContext
from app.modules import licensing, organization
from app.modules.analytics.domain.builtin import BUILTIN, BUILTIN_PREFIX
from app.modules.analytics.domain.definition import ReportDefinition
from app.modules.analytics.domain.schedule import FAILURES_BEFORE_PAUSE, Frequency, Recurrence
from app.modules.analytics.events import (
    ReportEmailRequested,
    ReportScheduleDue,
    ReportScheduleRan,
    ReportScheduleRecipientsSkipped,
    ReportScheduleSaved,
)
from app.modules.analytics.infra.models import ReportSchedule
from app.modules.analytics.service import library
from app.modules.analytics.service.compiler import check_people, check_withheld, named_fields
from app.modules.analytics.service.exports import (
    CONTENT_TYPES,
    FIELD_NOT_PERMITTED,
    PEOPLE_NOT_PERMITTED,
    Worker,
    fail_stalled_exports,
    render_file,
)
from app.modules.analytics.service.runner import resolve_provider
from app.modules.identity_access import MailRecipient, Subject, mail_recipients
from app.shared.db.repository import Repository
from app.shared.events import record_event
from app.shared.history import Change, Source, record_changes, stale_version
from app.shared.labels import html_label, label, plain_label
from app.shared.mail import (
    MAX_ATTACHMENT_BYTES,
    Attachment,
    Language,
    MailBrand,
    MailNotConfigured,
    MailRefused,
    OutgoingMail,
    mail_configured,
    queue_mail,
    wrap_html,
)
from app.shared.tenants import Keep, PausedCategory, Skip, each_tenant, stale_on_restore

log = get_logger(__name__)
SCHEDULE = "reports.schedule"
SEE_ALL = "settings.manage"
RECORD_TYPE = "report_schedule"
MAX_USERS = 50
MAX_GROUPS = 20
MAX_RECIPIENTS = 200  # after groups are expanded
DUE_BATCH = 50
# ADR-055 §6: a run due more than RESTORE_WINDOW (24 h) ago is recorded, never mailed late.
SKIPPED_TOO_LATE = "skipped_too_late"
FILE_NAMES = {"csv": "report.csv", "xlsx": "report.xlsx", "pdf": "report.pdf"}


class ScheduleRepository(Repository[ReportSchedule]):
    """Report schedules of the session's tenant."""

    model = ReportSchedule


@dataclass(frozen=True)
class ScheduleInput:
    """What the owner sets (all fields on create; the given ones on update)."""

    title: str
    report_ref: str
    frequency: Frequency
    at_time: time_type
    time_zone: str
    start_date: date
    end_date: date | None
    weekdays: tuple[int, ...]
    day_of_month: int | None
    recipient_users: tuple[uuid.UUID, ...]
    recipient_groups: tuple[uuid.UUID, ...]
    format: str
    content: str
    message: str | None


def _error(field_name: str, code: str) -> FieldError:
    return FieldError(field=f"body.{field_name}", code=code, message_key=f"errors.field.{code}")


def recurrence_of(row: ReportSchedule) -> Recurrence:
    """The timing of a stored schedule."""
    return Recurrence(
        frequency=Frequency(row.frequency),
        at=row.at_time,
        zone=row.time_zone,
        start=row.start_date,
        end=row.end_date,
        weekdays=tuple(row.weekdays or ()),
        day_of_month=row.day_of_month,
    )


async def definition_of(
    session: AsyncSession, subject: Subject, report_ref: str
) -> tuple[ReportDefinition, str] | None:
    """The report a schedule sends, as `subject` may open it: (definition, title), or None."""
    if report_ref.startswith(BUILTIN_PREFIX):
        builtin = BUILTIN.get(report_ref.removeprefix(BUILTIN_PREFIX))
        return (builtin.definition, builtin.code) if builtin else None
    try:
        found = await library.get_report(session, subject, uuid.UUID(report_ref))
    except (ValueError, NotFound):
        return None
    return ReportDefinition.model_validate(found.record.definition), found.record.name


async def _check(session: AsyncSession, subject: Subject, values: ScheduleInput) -> None:
    errors: list[FieldError] = []
    recurrence = Recurrence(
        values.frequency,
        values.at_time,
        values.time_zone,
        values.start_date,
        values.end_date,
        values.weekdays,
        values.day_of_month,
    )
    errors += [_error(name, code) for name, code in recurrence.problems()]
    if not values.recipient_users and not values.recipient_groups:
        errors.append(_error("recipient_users", "recipients_required"))
    if len(values.recipient_users) > MAX_USERS or len(values.recipient_groups) > MAX_GROUPS:
        errors.append(_error("recipient_users", "too_many_recipients"))
    known = await mail_recipients(session, list(values.recipient_users))
    if any(u not in known for u in values.recipient_users):
        errors.append(_error("recipient_users", "unknown_recipient"))
    groups = await organization.existing_unit_ids(session, "group", list(values.recipient_groups))
    if any(g not in groups for g in values.recipient_groups):
        errors.append(_error("recipient_groups", "unknown_recipient"))
    if await definition_of(session, subject, values.report_ref) is None:
        errors.append(_error("report_ref", "report_not_found"))
    if values.format not in CONTENT_TYPES:
        errors.append(_error("format", "invalid_choice"))
    if errors:
        raise ValidationFailed(errors=errors)


# --- email a report now (REQ-RPT-057) -------------------------------------------------------------


@dataclass(frozen=True)
class EmailInput:
    """A report emailed now: which, to whom, as what, with an optional note."""

    report_ref: str
    title: str | None
    recipient_users: tuple[uuid.UUID, ...]
    recipient_groups: tuple[uuid.UUID, ...]
    format: str
    content: str
    time_zone: str
    message: str | None


async def request_email(
    session: AsyncSession, subject: Subject, settings: Settings, values: EmailInput
) -> uuid.UUID:
    """Check it as a schedule is checked, then hand it to the worker; the email's id.

    The same rights as scheduling (`reports.schedule`: sending a report to others) and the
    same recipient rules: users and groups of the tenant only, each mailed their own copy.
    """
    _require(subject, settings)
    errors: list[FieldError] = []
    if not values.recipient_users and not values.recipient_groups:
        errors.append(_error("recipient_users", "recipients_required"))
    if len(values.recipient_users) > MAX_USERS or len(values.recipient_groups) > MAX_GROUPS:
        errors.append(_error("recipient_users", "too_many_recipients"))
    known = await mail_recipients(session, list(values.recipient_users))
    if any(u not in known for u in values.recipient_users):
        errors.append(_error("recipient_users", "unknown_recipient"))
    groups = await organization.existing_unit_ids(session, "group", list(values.recipient_groups))
    if any(g not in groups for g in values.recipient_groups):
        errors.append(_error("recipient_groups", "unknown_recipient"))
    if await definition_of(session, subject, values.report_ref) is None:
        errors.append(_error("report_ref", "report_not_found"))
    if values.format not in CONTENT_TYPES:
        errors.append(_error("format", "invalid_choice"))
    if errors:
        raise ValidationFailed(errors=errors)
    email_id = uuid.uuid4()
    await record_event(
        session,
        ReportEmailRequested(
            email_id=email_id,
            owner_id=subject.user_id,
            report_ref=values.report_ref,
            title=values.title,
            format=values.format,
            content=values.content,
            time_zone=values.time_zone,
            message=values.message,
            recipient_users=list(values.recipient_users),
            recipient_groups=list(values.recipient_groups),
        ),
        aggregate_id=email_id,
    )
    return email_id


async def send_email(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    payload: Mapping[str, Any],
    worker: Worker,
    settings: Settings,
) -> None:
    """The worker's half: re-check the sender now, then mail each recipient their copy.

    The sender's rights are read again at send time (they may have lost them since); nothing is
    mailed when they did, or when mail stopped working. The result is logged with codes only;
    each mail is in the mail log like every other (REQ-RPT-057 AC2).
    """
    sending = Sending(
        tenant_id=tenant_id,
        owner_id=uuid.UUID(str(payload["owner_id"])),
        title=payload.get("title"),
        report_ref=str(payload["report_ref"]),
        format=str(payload["format"]),
        content=str(payload["content"]),
        time_zone=str(payload["time_zone"]),
        message=payload.get("message"),
        recipient_users=tuple(uuid.UUID(str(u)) for u in payload.get("recipient_users", [])),
        recipient_groups=tuple(uuid.UUID(str(g)) for g in payload.get("recipient_groups", [])),
    )
    email_id = str(payload["email_id"])
    # D-201 (ADR-055): reports are not sent while the tenant is read-only; a request queued
    # just before the switch is refused here with its reason, never sent late.
    if not (await licensing.current_state(tenant_id)).allows_writes:
        log.warning("report_email_refused", email_id=email_id, problem="read_only_mode")
        return
    owner = await _owner_of(session, sending, worker)
    if isinstance(owner, str):
        log.warning("report_email_refused", email_id=email_id, problem=owner)
        return
    if not mail_configured(settings):
        log.warning("report_email_refused", email_id=email_id, problem="mail_not_configured")
        return
    report = await definition_of(session, owner, sending.report_ref)
    stop = await _report_problem(session, owner, report)
    if stop is not None or report is None:
        log.warning("report_email_refused", email_id=email_id, problem=stop or "report_removed")
        return
    definition, title_key = report
    outcome = _Outcome()
    await send_copies(session, settings, worker, sending, definition, title_key, outcome)
    log.info(
        "report_emailed",
        email_id=email_id,
        sent=outcome.sent,
        failed=outcome.failed,
        skipped=len(outcome.skipped),
        problems=sorted(set(outcome.problems)),
    )


def _snapshot(row: ReportSchedule) -> dict[str, Any]:
    return {
        "title": row.title,
        "report_ref": row.report_ref,
        "frequency": row.frequency,
        "at_time": row.at_time.isoformat(),
        "time_zone": row.time_zone,
        "weekdays": list(row.weekdays or ()),
        "day_of_month": row.day_of_month,
        "start_date": row.start_date.isoformat(),
        "end_date": row.end_date.isoformat() if row.end_date else None,
        "recipient_users": list(row.recipient_users),
        "recipient_groups": list(row.recipient_groups),
        "format": row.format,
        "content": row.content,
        "message": row.message,
        "status": row.status,
    }


def _apply(row: ReportSchedule, values: ScheduleInput) -> None:
    row.title = values.title.strip()
    row.report_ref = values.report_ref
    row.frequency = values.frequency.value
    row.at_time = values.at_time
    row.time_zone = values.time_zone
    row.start_date = values.start_date
    row.end_date = values.end_date
    row.weekdays = list(values.weekdays)
    row.day_of_month = values.day_of_month
    row.recipient_users = [str(u) for u in values.recipient_users]
    row.recipient_groups = [str(g) for g in values.recipient_groups]
    row.format = values.format
    row.content = values.content
    row.message = (values.message or "").strip() or None


def _require(subject: Subject, settings: Settings) -> None:
    if not subject.holds(SCHEDULE):
        raise PermissionDenied(params={"permission": SCHEDULE})
    if not mail_configured(settings):
        raise Conflict(code="mail_not_configured")


async def _saved(
    session: AsyncSession, row: ReportSchedule, before: Mapping[str, Any], source: Source
) -> None:
    after = _snapshot(row)
    changes = [Change(k, before.get(k), v) for k, v in after.items() if before.get(k) != v]
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=row.id,
        version=row.version,
        kind="created" if not before else "updated",
        changes=changes,
        source=source,
    )
    await record_event(
        session,
        ReportScheduleSaved(
            schedule_id=row.id,
            owner_id=row.owner_id,
            status=row.status,
            changed_fields=[c.field for c in changes],
        ),
        aggregate_id=row.id,
        aggregate_version=row.version,
    )


async def create_schedule(
    session: AsyncSession,
    subject: Subject,
    values: ScheduleInput,
    *,
    settings: Settings,
    source: Source,
) -> ReportSchedule:
    """A new active schedule owned by `subject`."""
    _require(subject, settings)
    await _check(session, subject, values)
    row = ReportSchedule(owner_id=subject.user_id, status="active", failures=0)
    _apply(row, values)
    row.next_run_at = recurrence_of(row).next_after(datetime.now(UTC))
    if row.next_run_at is None:
        raise ValidationFailed(errors=[_error("end_date", "schedule_never_runs")])
    await ScheduleRepository(session).add(row)
    await _saved(session, row, {}, source)
    return row


def _may_manage(subject: Subject, row: ReportSchedule) -> bool:
    return row.owner_id == subject.user_id or subject.holds(SEE_ALL)


async def get_schedule(
    session: AsyncSession, subject: Subject, schedule_id: uuid.UUID
) -> ReportSchedule:
    """A schedule the subject owns (or any, for administrators); 404 otherwise."""
    row = await session.scalar(
        select(ReportSchedule).where(
            ReportSchedule.id == schedule_id, ReportSchedule.deleted_at.is_(None)
        )
    )
    if row is None or not _may_manage(subject, row):
        raise NotFound(code="report_schedule_not_found")
    return row


async def list_schedules(session: AsyncSession, subject: Subject) -> list[ReportSchedule]:
    """The subject's schedules (every schedule for administrators), next run first."""
    query = select(ReportSchedule).where(ReportSchedule.deleted_at.is_(None))
    if not subject.holds(SEE_ALL):
        query = query.where(ReportSchedule.owner_id == subject.user_id)
    return list(
        await session.scalars(
            query.order_by(ReportSchedule.next_run_at.asc().nulls_last(), ReportSchedule.id)
        )
    )


async def update_schedule(  # noqa: PLR0913 - the change, explicit
    session: AsyncSession,
    subject: Subject,
    schedule_id: uuid.UUID,
    values: ScheduleInput,
    *,
    expected_version: int,
    settings: Settings,
    source: Source,
) -> ReportSchedule:
    """Replace the schedule's settings (If-Match); timing changes move the next run."""
    _require(subject, settings)
    row = await get_schedule(session, subject, schedule_id)
    if row.version != expected_version:
        raise await stale_version(session, row, expected_version=expected_version)
    await _check(session, subject, values)
    before = _snapshot(row)
    _apply(row, values)
    if row.status == "active":
        row.next_run_at = recurrence_of(row).next_after(datetime.now(UTC))
    row.version += 1
    await session.flush()
    await _saved(session, row, before, source)
    return row


async def set_paused(  # noqa: PLR0913 - the change, explicit
    session: AsyncSession,
    subject: Subject,
    schedule_id: uuid.UUID,
    *,
    paused: bool,
    expected_version: int,
    source: Source,
) -> ReportSchedule:
    """Pause, or resume (which clears the failure count and plans the next run)."""
    row = await get_schedule(session, subject, schedule_id)
    if row.version != expected_version:
        raise await stale_version(session, row, expected_version=expected_version)
    before = _snapshot(row)
    if paused:
        row.status, row.paused_reason = "paused", "paused_by_owner"
    else:
        if not subject.holds(SCHEDULE):
            raise PermissionDenied(params={"permission": SCHEDULE})
        row.next_run_at = recurrence_of(row).next_after(datetime.now(UTC))
        row.status = "active" if row.next_run_at else "finished"
        row.paused_reason, row.failures = None, 0
    row.version += 1
    await session.flush()
    await _saved(session, row, before, source)
    return row


async def delete_schedule(
    session: AsyncSession,
    subject: Subject,
    schedule_id: uuid.UUID,
    *,
    expected_version: int,
    source: Source,
) -> None:
    """Delete (soft): it never runs again."""
    row = await get_schedule(session, subject, schedule_id)
    await ScheduleRepository(session).soft_delete(row.id, expected_version=expected_version)
    await record_changes(
        session,
        record_type=RECORD_TYPE,
        record_id=row.id,
        version=row.version + 1,
        kind="deleted",
        changes=[],
        source=source,
    )
    await record_event(
        session,
        ReportScheduleSaved(
            schedule_id=row.id, owner_id=row.owner_id, status="deleted", changed_fields=[]
        ),
        aggregate_id=row.id,
    )


# --- runs --------------------------------------------------------------------------------------


# D-201 (ADR-055): scheduled reports pause while a licence is read-only; an export a person asked
# for is viewing their data, which read-only keeps (architecture.md §13), so lost exports are
# still failed everywhere.
SCHEDULES_WHEN_READ_ONLY = Skip(PausedCategory.REPORTS)
STALLED_WHEN_READ_ONLY = Keep("D-201: exports keep running; a lost one is still reported")


async def due_sweep(database: Database, settings: Settings) -> None:
    """Every minute: hand each due schedule to the worker and plan its next run."""
    del settings
    async for tenant in each_tenant(
        database, purpose="analytics__report_schedules", when_read_only=SCHEDULES_WHEN_READ_ONLY
    ):
        async with database.tenant_session(TenantContext(tenant)) as session:
            await enqueue_due(session, datetime.now(UTC))


async def stalled_sweep(database: Database, settings: Settings) -> None:
    """Every minute: fail exports that ran longer than every allowed attempt (a worker crash)."""
    stalled = datetime.now(UTC) - timedelta(
        seconds=settings.report_background_timeout_seconds * settings.consumer_max_attempts + 60
    )
    async for tenant in each_tenant(
        database, purpose="analytics__exports_stalled", when_read_only=STALLED_WHEN_READ_ONLY
    ):
        async with database.tenant_session(TenantContext(tenant)) as session:
            await fail_stalled_exports(session, stalled)


async def enqueue_due(session: AsyncSession, now: datetime) -> int:
    """Emit `due` for every active schedule whose time came; returns how many."""
    rows = list(
        await session.scalars(
            select(ReportSchedule)
            .where(
                ReportSchedule.status == "active",
                ReportSchedule.deleted_at.is_(None),
                ReportSchedule.next_run_at <= now,
            )
            .order_by(ReportSchedule.next_run_at)
            .limit(DUE_BATCH)
            .with_for_update(skip_locked=True)
        )
    )
    for row in rows:
        run_at = row.next_run_at or now
        row.next_run_at = recurrence_of(row).next_after(now)
        if row.next_run_at is None:
            row.status = "finished"  # REQ-RPT-052 AC3: it ends after its end date
        if stale_on_restore(run_at, now):
            await _skipped_too_late(session, row, run_at)
            continue
        await record_event(
            session, ReportScheduleDue(schedule_id=row.id, run_at=run_at), aggregate_id=row.id
        )
    await session.flush()
    return len(rows)


async def _skipped_too_late(session: AsyncSession, row: ReportSchedule, due_at: datetime) -> None:
    """Record a run too old to send (ADR-055 §6): its due time, nothing sent, never a failure.

    Yesterday's figures mailed days late would read as today's, and a long read-only spell would
    end in a burst of them. The owner sees the skipped run on the schedule, live; the failure count
    is untouched, as nothing failed.
    """
    row.last_run_at = due_at
    row.last_sent, row.last_failed = 0, 0
    row.last_result = SKIPPED_TOO_LATE
    log.info("report_schedule_skipped_too_late", schedule_id=str(row.id), due_at=due_at.isoformat())
    await session.flush()
    await record_event(
        session,
        ReportScheduleRan(
            schedule_id=row.id,
            owner_id=row.owner_id,
            result=SKIPPED_TOO_LATE,
            sent=0,
            failed=0,
            paused=row.status == "paused",
        ),
        aggregate_id=row.id,
    )


@dataclass(frozen=True)
class Sending:
    """What one sending mails: a scheduled run, or a report emailed now (REQ-RPT-057)."""

    tenant_id: uuid.UUID
    owner_id: uuid.UUID
    title: str | None  # None: the report's own name
    report_ref: str
    format: str
    content: str
    time_zone: str
    message: str | None
    recipient_users: tuple[uuid.UUID, ...]
    recipient_groups: tuple[uuid.UUID, ...]


def sending_of(row: ReportSchedule) -> Sending:
    """A scheduled run's sending."""
    return Sending(
        tenant_id=row.tenant_id,
        owner_id=row.owner_id,
        title=row.title,
        report_ref=row.report_ref,
        format=row.format,
        content=row.content,
        time_zone=row.time_zone,
        message=row.message,
        recipient_users=tuple(uuid.UUID(u) for u in row.recipient_users),
        recipient_groups=tuple(uuid.UUID(g) for g in row.recipient_groups),
    )


@dataclass(frozen=True)
class _Copy:
    """One recipient's file of a scheduled report (a FileSpec for render_file)."""

    tenant_id: uuid.UUID
    requested_by: uuid.UUID
    title: str
    definition: dict[str, Any]
    format: str
    content: str
    language: str
    time_zone: str


@dataclass
class _Outcome:
    sent: int = 0
    failed: int = 0
    problems: list[str] = field(default_factory=list)
    # Recipients who may not see a field the report uses (ADR-047 §5): left out, not failed;
    # the owner is told who in one notice per run.
    skipped: list[uuid.UUID] = field(default_factory=list)


def _mail(  # noqa: PLR0913 - the message's parts, keyword-only
    row: Sending,
    *,
    title: str,
    language: Language,
    data: bytes,
    brand: MailBrand,
    to: str,
) -> OutgoingMail:
    # Mail: no directional marks in the subject or plain text; <bdi> in the HTML part.
    subject_line = plain_label("reports.mail_subject", language, title=title)
    intro = plain_label("reports.mail_intro", language, title=title)
    intro_html = html_label("reports.mail_intro", language, title=title)
    note = row.message or ""
    content = f"<p>{intro_html}</p>" + (f"<p>{escape(note)}</p>" if note else "")
    return OutgoingMail(
        kind="report",
        to=(to,),
        language=language,
        subject=subject_line,
        text=f"{intro}\n\n{note}".strip(),
        html=wrap_html(content, brand=brand, language=language, title=subject_line),
        attachments=(
            Attachment(FILE_NAMES[row.format], CONTENT_TYPES[row.format].split(";")[0], data),
        ),
    )


async def _owner(session: AsyncSession, row: ReportSchedule, worker: Worker) -> Subject | str:
    """The owner's permissions now, or the problem that stops the run."""
    return await _owner_of(session, sending_of(row), worker)


async def _owner_of(session: AsyncSession, sending: Sending, worker: Worker) -> Subject | str:
    """The sender's permissions now, or the problem that stops the sending."""
    if worker.load_subject is None:
        return "owner_not_allowed"
    try:
        owner = await worker.load_subject(session, sending.tenant_id, sending.owner_id)
    except AppError as error:
        # Retrying will not bring a missing service back; record the run as failed instead of
        # letting it dead-letter unseen, so failures count towards pausing (REQ-RPT-056).
        log.error("report_subject_unavailable", code=error.code)  # noqa: TRY400 - code only
        return "report_failed"
    return owner if owner.holds(SCHEDULE) else "owner_not_allowed"


async def _report_problem(
    session: AsyncSession, owner: Subject, report: tuple[ReportDefinition, str] | None
) -> str | None:
    """Why the run stops and the schedule pauses before any file, or None.

    The report is gone, or it names a field the owner's roles now hide or mask (ADR-047 §5): a
    schedule mails with its owner's access, so the owner must still read every field it uses.
    """
    if report is None:
        return "report_removed"
    definition = report[0]
    try:
        provider = resolve_provider(definition.entity, owner)
    except (NotFound, PermissionDenied):
        return None  # the entity itself: each recipient's own run says so
    source = await provider.source(session, owner)
    try:
        check_withheld(definition, source)
    except PermissionDenied:
        return FIELD_NOT_PERMITTED
    try:
        # REQ-DSH-040: an owner who lost the right to per-person measures stops their schedule
        # with that reason, never mailing what they may no longer see (lane B's condition 4).
        check_people(definition, source)
    except PermissionDenied:
        return PEOPLE_NOT_PERMITTED
    return None


def _copy_for(
    row: Sending,
    definition: ReportDefinition,
    title_key: str,
    user_id: uuid.UUID,
    language: str,
) -> _Copy:
    """One recipient's file, in their language, built with their rights."""
    title = (
        label(f"report.{title_key}", language)
        if row.report_ref.startswith(BUILTIN_PREFIX)
        else title_key
    )
    return _Copy(
        tenant_id=row.tenant_id,
        requested_by=user_id,
        title=row.title or title,
        definition=definition.model_dump(mode="json", by_alias=True),
        format=row.format,
        content=row.content,
        language=language,
        time_zone=row.time_zone,
    )


async def _deliver(  # noqa: PLR0913, PLR0917 - one recipient's mail and the run's tally
    session: AsyncSession,
    settings: Settings,
    row: Sending,
    copy: _Copy,
    recipient: MailRecipient,
    data: bytes,
    brands: dict[str, Any],
    outcome: _Outcome,
) -> None:
    """Mail one rendered file, counting it sent or failed."""
    if len(data) > MAX_ATTACHMENT_BYTES:
        outcome.failed += 1  # V1: a sign-in link instead (REQ-RPT-054)
        outcome.problems.append("attachment_too_large")
        return
    language = recipient.language
    if language not in brands:
        brands[language] = await organization.email_branding(
            session, settings, row.tenant_id, language
        )
    mail = _mail(
        row,
        title=copy.title,
        language=language,
        data=data,
        brand=brands[language],
        to=recipient.email,
    )
    try:
        await queue_mail(session, settings, mail)
    except (MailNotConfigured, MailRefused) as error:
        outcome.failed += 1
        outcome.problems.append(getattr(error, "code", "mail_refused"))
        return
    outcome.sent += 1


async def send_copies(  # noqa: PLR0913, PLR0917 - one sending's parts, explicit
    session: AsyncSession,
    settings: Settings,
    worker: Worker,
    sending: Sending,
    definition: ReportDefinition,
    title_key: str,
    outcome: _Outcome,
) -> bool:
    """Mail each recipient their own file: built with their rights, in their language.

    Groups are expanded to their members; a person is mailed once. False when nobody could be
    mailed at all (no recipient with an address).
    """
    group_ids = frozenset(sending.recipient_groups)
    members = (
        list(await session.scalars(organization.users_in_groups(group_ids))) if group_ids else []
    )
    wanted = list(dict.fromkeys([*sending.recipient_users, *members]))
    recipients = await mail_recipients(session, wanted[:MAX_RECIPIENTS])
    if not recipients:
        return False
    brands: dict[str, Any] = {}
    for user_id, recipient in recipients.items():
        copy = _copy_for(sending, definition, title_key, user_id, recipient.language)
        rendered = await render_file(session, copy, worker)
        if rendered == FIELD_NOT_PERMITTED:
            outcome.skipped.append(user_id)
        elif isinstance(rendered, str):
            outcome.failed += 1
            outcome.problems.append(rendered)
        else:
            path, _rows = rendered
            try:
                data = path.read_bytes()
            finally:
                path.unlink(missing_ok=True)
            await _deliver(session, settings, sending, copy, recipient, data, brands, outcome)
    return True


async def run_schedule(
    session: AsyncSession, schedule_id: uuid.UUID, worker: Worker, settings: Settings
) -> ReportSchedule | None:
    """Send one run: a file per recipient, as that recipient sees the report."""
    row = await session.get(ReportSchedule, schedule_id, with_for_update=True)
    if row is None or row.deleted_at is not None:
        return row
    outcome = _Outcome()
    problem: str | None = None
    owner = await _owner(session, row, worker)
    if isinstance(owner, str):
        return await _ran(session, row, outcome, owner, pause=owner == "owner_not_allowed")
    if not mail_configured(settings):
        return await _ran(session, row, outcome, "mail_not_configured")
    report = await definition_of(session, owner, row.report_ref)
    stop = await _report_problem(session, owner, report)
    if stop is not None or report is None:
        return await _ran(session, row, outcome, stop or "report_removed", pause=True)
    definition, title_key = report
    if not await send_copies(
        session, settings, worker, sending_of(row), definition, title_key, outcome
    ):
        return await _ran(session, row, outcome, "no_recipients")
    if outcome.sent == 0:
        fallback = FIELD_NOT_PERMITTED if outcome.skipped else "no_recipients"
        problem = outcome.problems[0] if outcome.problems else fallback
    ran = await _ran(session, row, outcome, problem)
    if outcome.skipped:
        await _tell_skipped(session, ran, worker, definition, outcome.skipped)
    return ran


async def _withheld_for(  # noqa: PLR0913 - the run's parts, explicit
    session: AsyncSession,
    worker: Worker,
    row: ReportSchedule,
    user_id: uuid.UUID,
    *,
    names: set[str],
    entity: str,
) -> set[str]:
    """Which of the report's fields this recipient's roles withhold (codes, never values)."""
    if worker.load_subject is None:
        return set()
    try:
        subject = await worker.load_subject(session, row.tenant_id, user_id)
        provider = resolve_provider(entity, subject)
    except AppError:
        return set()
    source = await provider.source(session, subject)
    return names & source.withheld


async def _tell_skipped(
    session: AsyncSession,
    row: ReportSchedule,
    worker: Worker,
    definition: ReportDefinition,
    skipped: list[uuid.UUID],
) -> None:
    """One event per run naming who was left out and which fields (the owner's notice)."""
    names = set(named_fields(definition))
    fields: set[str] = set()
    for user_id in skipped:
        fields |= await _withheld_for(
            session, worker, row, user_id, names=names, entity=definition.entity
        )
    await record_event(
        session,
        ReportScheduleRecipientsSkipped(
            schedule_id=row.id,
            owner_id=row.owner_id,
            ran_at=row.last_run_at or datetime.now(UTC),
            entity=definition.entity,
            skipped=skipped,
            fields=sorted(fields),
        ),
        aggregate_id=row.id,
    )


async def _ran(
    session: AsyncSession,
    row: ReportSchedule,
    outcome: _Outcome,
    problem: str | None,
    *,
    pause: bool = False,
) -> ReportSchedule:
    """Record the run on the schedule, pause it when needed, and tell the owner live."""
    row.last_run_at = datetime.now(UTC)
    row.last_sent, row.last_failed = outcome.sent, outcome.failed
    row.last_result = problem or "sent"
    if problem is None:
        row.failures = 0
    else:
        row.failures = (row.failures or 0) + 1
        if pause or row.failures >= FAILURES_BEFORE_PAUSE:
            row.status = "paused"
            row.paused_reason = problem if pause else "too_many_failures"
        log.warning("report_schedule_failed", schedule_id=str(row.id), problem=problem)
    await session.flush()
    await record_event(
        session,
        ReportScheduleRan(
            schedule_id=row.id,
            owner_id=row.owner_id,
            result=row.last_result,
            sent=outcome.sent,
            failed=outcome.failed,
            paused=row.status == "paused",
        ),
        aggregate_id=row.id,
    )
    return row
