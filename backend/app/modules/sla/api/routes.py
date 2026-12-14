"""SLA set-up API (WP-025): working calendars, holiday lists, holidays, policies, settings.

HTTP only: schemas, dependencies and status codes; the rules live in the services. Reading
needs `sla.view`, every change `sla.manage` (checked in the service) and is audited.
"""

import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal, cast

from fastapi import APIRouter, Depends, Path, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.authorization import require_permission
from app.core.body_limit import body_limit
from app.core.database import TenantSession
from app.core.errors import ProblemDetail, ValidationFailed
from app.modules.audit import AuditNote, audited
from app.modules.identity_access import Subject
from app.modules.sla.domain.calendar import HolidayPart
from app.modules.sla.domain.escalation import ActionKind, Anchor, Level, RecipientKind
from app.modules.sla.domain.ical import MAX_BYTES
from app.modules.sla.domain.policy import (
    CalendarSource,
    PriorityRule,
    ReopenRule,
    TargetKind,
    TargetUnit,
)
from app.modules.sla.domain.setup import WeekPreset
from app.modules.sla.infra.models import (
    SlaCalendarException,
    SlaHoliday,
    SlaReapplyJob,
    SlaSettings,
)
from app.modules.sla.service import (
    breach,
    calendars,
    holidays,
    policies,
    policy_check,
    reapply,
    records,
    sites,
    special_hours,
)
from app.modules.sla.service.access import VIEW
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.ratelimit import rate_limit
from app.shared.history import source_of
from app.shared.history.config_api import (
    ConfigHistoryOut,
    ConfigVersionDetailOut,
    detail_out,
    history_out,
)

Responses = dict[int | str, dict[str, Any]]
RESPONSES: Responses = {
    401: {"model": ProblemDetail, "description": "Not signed in."},
    403: {"model": ProblemDetail, "description": "Missing permission or licence feature."},
    404: {"model": ProblemDetail, "description": "No such calendar, list or holiday."},
}
CONFLICT: Responses = {409: {"model": ProblemDetail, "description": "Stale If-Match or in use."}}
HHMM = r"^([01]\d|2[0-4]):[0-5]\d$"

router = APIRouter(
    prefix="/sla",
    tags=["sla"],
    dependencies=[Depends(rate_limit("sla"))],
    responses=RESPONSES,
)
Viewer = Annotated[Subject, Depends(require_permission(VIEW))]


# --- schemas ------------------------------------------------------------------------------------


class SlaWorkingPeriod(BaseModel):
    """One working period on a weekday; an end not after the start runs past midnight."""

    model_config = ConfigDict(extra="forbid")

    weekday: int = Field(ge=0, le=6, description="0 = Monday ... 6 = Sunday.")
    start: str = Field(pattern=HHMM, examples=["09:00"])
    end: str = Field(pattern=HHMM, examples=["18:00"], description="24:00 is midnight.")


class SlaCalendarUser(BaseModel):
    """A site or support group that names the calendar."""

    id: uuid.UUID
    name: str


class SlaSpecialHoursOut(BaseModel):
    """Special working hours for a date range: inside it, this week replaces the calendar's."""

    id: uuid.UUID
    calendar_id: uuid.UUID
    name: str
    starts_on: date
    ends_on: date
    week: list[SlaWorkingPeriod] = Field(description="A weekday without periods is closed.")
    version: int

    @classmethod
    def of(cls, row: SlaCalendarException) -> "SlaSpecialHoursOut":
        """The API form of a range."""
        return cls(
            id=row.id,
            calendar_id=row.calendar_id,
            name=row.name,
            starts_on=row.starts_on,
            ends_on=row.ends_on,
            week=[SlaWorkingPeriod.model_validate(p) for p in row.week],
            version=row.version,
        )


class SlaSpecialHoursIn(BaseModel):
    """New special hours for a date range (e.g. Ramadan, with a Friday prayer break)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    starts_on: date
    ends_on: date
    week: list[SlaWorkingPeriod] = Field(default_factory=list, max_length=28)


class SlaSpecialHoursPatch(BaseModel):
    """What to change (only what is sent)."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    starts_on: date | None = None
    ends_on: date | None = None
    week: list[SlaWorkingPeriod] | None = Field(default=None, max_length=28)


class SlaCalendarOut(BaseModel):
    """A working calendar, who uses it and what you may do with it."""

    id: uuid.UUID
    name: str
    labels: dict[str, str] = Field(description="Its name in other languages (ar, ur).")
    time_zone: str
    kind: str = Field(description="`sla_calendar_kind.<code>`: hours or around the clock.")
    system_key: str | None = Field(description="`sla_calendar.<key>`: a calendar every tenant has.")
    week: list[SlaWorkingPeriod]
    holiday_list_ids: list[uuid.UUID]
    used_by_sites: list[SlaCalendarUser]
    used_by_groups: list[SlaCalendarUser]
    fixed: bool = Field(description="Around the clock: only the name can change.")
    can_manage: bool
    delete_refusal: str | None = Field(description="`action_reason.<code>` when it cannot go.")
    special_hours: list[SlaSpecialHoursOut] = Field(
        description="Other hours for date ranges, by first day."
    )
    version: int

    @classmethod
    def of(cls, view: calendars.CalendarView) -> "SlaCalendarOut":
        """The API form of a calendar view."""
        row = view.calendar
        return cls(
            id=row.id,
            name=row.name,
            labels=dict(row.labels),
            time_zone=row.time_zone,
            kind=row.kind,
            system_key=row.system_key,
            week=[SlaWorkingPeriod.model_validate(p) for p in row.week],
            holiday_list_ids=view.holiday_list_ids,
            used_by_sites=[SlaCalendarUser(id=s.id, name=s.name) for s in view.users.sites],
            used_by_groups=[SlaCalendarUser(id=g.id, name=g.name) for g in view.users.groups],
            fixed=view.fixed,
            can_manage=view.can_manage,
            delete_refusal=view.delete_refusal,
            special_hours=[SlaSpecialHoursOut.of(x) for x in view.special],
            version=row.version,
        )


class SlaCalendarIn(BaseModel):
    """A new operating-hours calendar: a week, or a preset (Monday to Friday by default)."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    labels: dict[str, str] = Field(default_factory=dict)
    time_zone: str = Field(min_length=1, max_length=64, examples=["Asia/Karachi"])
    preset: WeekPreset | None = None
    week: list[SlaWorkingPeriod] | None = Field(default=None, max_length=28)
    holiday_list_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)


class SlaCalendarPatch(BaseModel):
    """What to change (only what is sent); `holiday_list_ids` replaces the lists."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    labels: dict[str, str] | None = None
    time_zone: str | None = Field(default=None, min_length=1, max_length=64)
    preset: WeekPreset | None = None
    week: list[SlaWorkingPeriod] | None = Field(default=None, max_length=28)
    holiday_list_ids: list[uuid.UUID] | None = Field(default=None, max_length=20)


class SlaHolidayListOut(BaseModel):
    """A holiday list, how many holidays it holds and the calendars that use it."""

    id: uuid.UUID
    name: str
    labels: dict[str, str]
    holiday_count: int
    calendar_ids: list[uuid.UUID]
    can_manage: bool
    version: int

    @classmethod
    def of(cls, view: holidays.HolidayListView) -> "SlaHolidayListOut":
        """The API form of a holiday list view."""
        row = view.holiday_list
        return cls(
            id=row.id,
            name=row.name,
            labels=dict(row.labels),
            holiday_count=view.holiday_count,
            calendar_ids=view.calendar_ids,
            can_manage=view.can_manage,
            version=row.version,
        )


class SlaHolidayListIn(BaseModel):
    """A new holiday list."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    labels: dict[str, str] = Field(default_factory=dict)


class SlaHolidayListPatch(BaseModel):
    """What to change (only what is sent)."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    labels: dict[str, str] | None = None


class SlaHolidayOut(BaseModel):
    """One holiday: a date or a range of whole days, or a half day."""

    id: uuid.UUID
    list_id: uuid.UUID
    name: str
    starts_on: date
    ends_on: date
    part: HolidayPart = Field(description="`sla_holiday_part.<code>`.")
    needs_review: bool = Field(description="Copied to this year: check the date.")
    origin: str = Field(description="`sla_holiday_origin.<code>`.")
    version: int

    @classmethod
    def of(cls, row: SlaHoliday) -> "SlaHolidayOut":
        """The API form of a holiday."""
        return cls(
            id=row.id,
            list_id=row.list_id,
            name=row.name,
            starts_on=row.starts_on,
            ends_on=row.ends_on,
            part=HolidayPart(row.part),
            needs_review=row.needs_review,
            origin=row.origin,
            version=row.version,
        )


class SlaHolidayIn(BaseModel):
    """A new holiday; `ends_on` defaults to `starts_on`."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    starts_on: date
    ends_on: date | None = None
    part: HolidayPart = HolidayPart.FULL


class SlaHolidayPatch(BaseModel):
    """What to change; a saved holiday is no longer flagged for review unless `needs_review`."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    starts_on: date | None = None
    ends_on: date | None = None
    part: HolidayPart | None = None
    needs_review: bool = False


class SlaSkippedHoliday(BaseModel):
    """A holiday the import or copy left out, and why (`sla_import_skip.<code>`)."""

    name: str | None
    reason: str


class SlaHolidayImportOut(BaseModel):
    """What an import or a copy added and what it skipped."""

    created: list[SlaHolidayOut]
    skipped: list[SlaSkippedHoliday]

    @classmethod
    def of(cls, report: holidays.ImportReport) -> "SlaHolidayImportOut":
        """The API form of an import report."""
        return cls(
            created=[SlaHolidayOut.of(h) for h in report.created],
            skipped=[SlaSkippedHoliday(name=n, reason=r) for n, r in report.skipped],
        )


class SlaCopyYearIn(BaseModel):
    """Copy the holidays that start in `year` to the year after."""

    model_config = ConfigDict(extra="forbid")

    year: int = Field(ge=2000, le=2200)


class UploadTarget(BaseModel):
    """The Idempotency-Key fingerprint of an iCalendar upload."""

    list_id: uuid.UUID
    size: int
    head: str


def _sent(body: BaseModel) -> dict[str, Any]:
    values = {name: getattr(body, name) for name in body.model_fields_set}
    if "week" in values and values["week"] is not None:
        values["week"] = [p.model_dump() for p in values["week"]]
    return values


# --- calendars ----------------------------------------------------------------------------------


@router.get("/calendars", summary="Working calendars")
async def list_calendars(session: TenantSession, subject: Viewer) -> list[SlaCalendarOut]:
    """Every calendar: around the clock and the default operating hours first."""
    return [SlaCalendarOut.of(v) for v in await calendars.list_calendars(session, subject)]


@router.post(
    "/calendars",
    summary="Create a working calendar",
    status_code=status.HTTP_201_CREATED,
    response_model=SlaCalendarOut,
)
async def create_calendar(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    body: SlaCalendarIn,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    idempotency: Idempotency,
    note: Annotated[AuditNote, audited("sla.calendar_created", object_type="sla_calendar")],
) -> Response:
    """Needs `sla.manage`. A week or a preset in a time zone, with holiday lists."""
    note.skip = True

    async def go() -> Created:
        view = await calendars.create_calendar(
            session, subject, _sent(body) | {"labels": body.labels}, source=source_of(request)
        )
        note.skip = False
        note.object_id = str(view.calendar.id)
        out = SlaCalendarOut.of(view)
        return Created(body=out, headers={"ETag": f'"{out.version}"'})

    return await idempotency.run(body, go, status_code=status.HTTP_201_CREATED)


@router.get("/calendars/{calendar_id}", summary="One working calendar")
async def get_calendar(
    calendar_id: uuid.UUID, session: TenantSession, subject: Viewer, response: Response
) -> SlaCalendarOut:
    """A calendar with its holiday lists and the sites and groups that use it."""
    view = await calendars.get_calendar(session, subject, calendar_id)
    set_etag(response, view.calendar.version)
    return SlaCalendarOut.of(view)


class SlaOpenRecordsOut(BaseModel):
    """How many records a calendar change would reach."""

    count: int = Field(description="Records with an open target on this calendar.")


@router.get("/calendars/{calendar_id}/open-records", summary="Open records on a calendar")
async def calendar_open_records(
    calendar_id: uuid.UUID, session: TenantSession, subject: Viewer
) -> SlaOpenRecordsOut:
    """REQ-SLA-010 AC3: shown before saving; the change reaches them at their next recalculation."""
    await calendars.get_calendar(session, subject, calendar_id)  # 404 when it is not there
    return SlaOpenRecordsOut(count=await records.open_records_on_calendar(session, calendar_id))


@router.patch(
    "/calendars/{calendar_id}",
    summary="Change a working calendar",
    responses=CONFLICT,
    dependencies=[
        audited("sla.calendar_changed", object_type="sla_calendar", object_param="calendar_id")
    ],
)
async def update_calendar(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    calendar_id: uuid.UUID,
    body: SlaCalendarPatch,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    response: Response,
) -> SlaCalendarOut:
    """Needs `sla.manage` and If-Match. Around the clock: only its name and translations."""
    view = await calendars.update_calendar(
        session,
        subject,
        calendar_id,
        _sent(body),
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, view.calendar.version)
    return SlaCalendarOut.of(view)


@router.delete(
    "/calendars/{calendar_id}",
    summary="Delete a working calendar",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=CONFLICT,
    dependencies=[
        audited("sla.calendar_deleted", object_type="sla_calendar", object_param="calendar_id")
    ],
)
async def delete_calendar(
    calendar_id: uuid.UUID,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    request: Request,
) -> None:
    """Needs `sla.manage`. Refused (409) for a system calendar and one a site or group uses."""
    await calendars.delete_calendar(
        session, subject, calendar_id, expected_version=version, source=source_of(request)
    )


# --- special date-range hours ---------------------------------------------------------------


@router.post(
    "/calendars/{calendar_id}/special-hours",
    summary="Add special hours for a date range",
    status_code=status.HTTP_201_CREATED,
    response_model=SlaSpecialHoursOut,
)
async def add_special_hours(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    calendar_id: uuid.UUID,
    body: SlaSpecialHoursIn,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    idempotency: Idempotency,
    note: Annotated[
        AuditNote,
        audited(
            "sla.special_hours_changed", object_type="sla_calendar", object_param="calendar_id"
        ),
    ],
) -> Response:
    """Needs `sla.manage`. Ranges of one calendar never overlap (422)."""
    del note

    async def go() -> Created:
        row = await special_hours.add_special_hours(
            session, subject, calendar_id, _sent(body), source=source_of(request)
        )
        return Created(body=SlaSpecialHoursOut.of(row), headers={"ETag": f'"{row.version}"'})

    return await idempotency.run(body, go, status_code=status.HTTP_201_CREATED)


@router.patch(
    "/calendars/{calendar_id}/special-hours/{special_id}",
    summary="Change special hours",
    responses=CONFLICT,
    dependencies=[
        audited("sla.special_hours_changed", object_type="sla_calendar", object_param="calendar_id")
    ],
)
async def update_special_hours(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    calendar_id: uuid.UUID,
    special_id: uuid.UUID,
    body: SlaSpecialHoursPatch,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    response: Response,
) -> SlaSpecialHoursOut:
    """Needs `sla.manage` and If-Match."""
    row = await special_hours.update_special_hours(
        session,
        subject,
        calendar_id,
        special_id,
        _sent(body),
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, row.version)
    return SlaSpecialHoursOut.of(row)


@router.delete(
    "/calendars/{calendar_id}/special-hours/{special_id}",
    summary="Remove special hours",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=CONFLICT,
    dependencies=[
        audited("sla.special_hours_changed", object_type="sla_calendar", object_param="calendar_id")
    ],
)
async def delete_special_hours(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    calendar_id: uuid.UUID,
    special_id: uuid.UUID,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    request: Request,
) -> None:
    """Needs `sla.manage`. The calendar's normal week applies on those dates again."""
    await special_hours.delete_special_hours(
        session,
        subject,
        calendar_id,
        special_id,
        expected_version=version,
        source=source_of(request),
    )


# --- holiday lists ------------------------------------------------------------------------------


@router.get("/holiday-lists", summary="Holiday lists")
async def list_holiday_lists(session: TenantSession, subject: Viewer) -> list[SlaHolidayListOut]:
    """Every holiday list by name."""
    return [SlaHolidayListOut.of(v) for v in await holidays.list_holiday_lists(session, subject)]


@router.post(
    "/holiday-lists",
    summary="Create a holiday list",
    status_code=status.HTTP_201_CREATED,
    response_model=SlaHolidayListOut,
)
async def create_holiday_list(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    body: SlaHolidayListIn,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    idempotency: Idempotency,
    note: Annotated[AuditNote, audited("sla.holiday_list_created", object_type="sla_holiday_list")],
) -> Response:
    """Needs `sla.manage`."""
    note.skip = True

    async def go() -> Created:
        view = await holidays.create_holiday_list(
            session, subject, body.model_dump(), source=source_of(request)
        )
        note.skip = False
        note.object_id = str(view.holiday_list.id)
        out = SlaHolidayListOut.of(view)
        return Created(body=out, headers={"ETag": f'"{out.version}"'})

    return await idempotency.run(body, go, status_code=status.HTTP_201_CREATED)


@router.get("/holiday-lists/{list_id}", summary="One holiday list")
async def get_holiday_list(
    list_id: uuid.UUID, session: TenantSession, subject: Viewer, response: Response
) -> SlaHolidayListOut:
    """A holiday list with its count and the calendars that use it."""
    view = await holidays.get_holiday_list(session, subject, list_id)
    set_etag(response, view.holiday_list.version)
    return SlaHolidayListOut.of(view)


@router.patch(
    "/holiday-lists/{list_id}",
    summary="Change a holiday list",
    responses=CONFLICT,
    dependencies=[
        audited("sla.holiday_list_changed", object_type="sla_holiday_list", object_param="list_id")
    ],
)
async def update_holiday_list(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    list_id: uuid.UUID,
    body: SlaHolidayListPatch,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    response: Response,
) -> SlaHolidayListOut:
    """Needs `sla.manage` and If-Match."""
    view = await holidays.update_holiday_list(
        session, subject, list_id, _sent(body), expected_version=version, source=source_of(request)
    )
    set_etag(response, view.holiday_list.version)
    return SlaHolidayListOut.of(view)


@router.delete(
    "/holiday-lists/{list_id}",
    summary="Delete a holiday list",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=CONFLICT,
    dependencies=[
        audited("sla.holiday_list_deleted", object_type="sla_holiday_list", object_param="list_id")
    ],
)
async def delete_holiday_list(
    list_id: uuid.UUID,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    request: Request,
) -> None:
    """Needs `sla.manage`. The calendars that used it stop using it."""
    await holidays.delete_holiday_list(
        session, subject, list_id, expected_version=version, source=source_of(request)
    )


# --- holidays -----------------------------------------------------------------------------------


@router.get("/holiday-lists/{list_id}/holidays", summary="A list's holidays")
async def list_holidays(
    list_id: uuid.UUID,
    session: TenantSession,
    subject: Viewer,
    year: Annotated[int | None, Query(ge=2000, le=2200)] = None,
) -> list[SlaHolidayOut]:
    """By date; `year`: the holidays that touch that year."""
    rows = await holidays.list_holidays(session, subject, list_id, year=year)
    return [SlaHolidayOut.of(row) for row in rows]


@router.post(
    "/holiday-lists/{list_id}/holidays",
    summary="Add a holiday",
    status_code=status.HTTP_201_CREATED,
    response_model=SlaHolidayOut,
)
async def add_holiday(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    list_id: uuid.UUID,
    body: SlaHolidayIn,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    idempotency: Idempotency,
    note: Annotated[
        AuditNote,
        audited("sla.holidays_changed", object_type="sla_holiday_list", object_param="list_id"),
    ],
) -> Response:
    """Needs `sla.manage`. A date, a range of whole days, or a morning or afternoon off."""
    del note

    async def go() -> Created:
        row = await holidays.add_holiday(
            session, subject, list_id, body.model_dump(), source=source_of(request)
        )
        return Created(body=SlaHolidayOut.of(row), headers={"ETag": f'"{row.version}"'})

    return await idempotency.run(body, go, status_code=status.HTTP_201_CREATED)


@router.patch(
    "/holiday-lists/{list_id}/holidays/{holiday_id}",
    summary="Change a holiday",
    responses=CONFLICT,
    dependencies=[
        audited("sla.holidays_changed", object_type="sla_holiday_list", object_param="list_id")
    ],
)
async def update_holiday(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    list_id: uuid.UUID,
    holiday_id: uuid.UUID,
    body: SlaHolidayPatch,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    response: Response,
) -> SlaHolidayOut:
    """Needs `sla.manage` and If-Match. Saving clears "check this date" unless it is sent."""
    values = _sent(body) | {"needs_review": body.needs_review}
    row = await holidays.update_holiday(
        session,
        subject,
        list_id,
        holiday_id,
        values,
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, row.version)
    return SlaHolidayOut.of(row)


@router.delete(
    "/holiday-lists/{list_id}/holidays/{holiday_id}",
    summary="Remove a holiday",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=CONFLICT,
    dependencies=[
        audited("sla.holidays_changed", object_type="sla_holiday_list", object_param="list_id")
    ],
)
async def delete_holiday(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    list_id: uuid.UUID,
    holiday_id: uuid.UUID,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    request: Request,
) -> None:
    """Needs `sla.manage`."""
    await holidays.delete_holiday(
        session, subject, list_id, holiday_id, expected_version=version, source=source_of(request)
    )


@router.post(
    "/holiday-lists/{list_id}/import",
    summary="Import holidays from an iCalendar file",
    # Room past its own 1 MB check, so an oversized file gets its own 422, not the cap's 413.
    dependencies=[Depends(body_limit(2 * 1024 * 1024))],
    status_code=status.HTTP_201_CREATED,
    response_model=SlaHolidayImportOut,
)
async def import_holidays(  # noqa: PLR0913 - FastAPI dependencies
    *,
    list_id: uuid.UUID,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    idempotency: Idempotency,
    note: Annotated[
        AuditNote,
        audited("sla.holidays_imported", object_type="sla_holiday_list", object_param="list_id"),
    ],
) -> Response:
    """Needs `sla.manage`. The raw .ics file as the body (up to 1 MB); reports what it skipped."""
    content = bytearray()
    async for piece in request.stream():
        content += piece
        if len(content) > MAX_BYTES:
            raise ValidationFailed(code="ical_too_large")
    target = UploadTarget(list_id=list_id, size=len(content), head=bytes(content[:64]).hex())

    async def go() -> Created:
        report = await holidays.import_ical(
            session, subject, list_id, bytes(content), source=source_of(request)
        )
        note.details = {"created": len(report.created), "skipped": len(report.skipped)}
        return Created(body=SlaHolidayImportOut.of(report))

    return await idempotency.run(target, go, status_code=status.HTTP_201_CREATED)


@router.post(
    "/holiday-lists/{list_id}/copy-year",
    summary="Copy a year's holidays to the next year",
    status_code=status.HTTP_201_CREATED,
    response_model=SlaHolidayImportOut,
)
async def copy_year(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    list_id: uuid.UUID,
    body: SlaCopyYearIn,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    idempotency: Idempotency,
    note: Annotated[
        AuditNote,
        audited("sla.holidays_copied", object_type="sla_holiday_list", object_param="list_id"),
    ],
) -> Response:
    """Needs `sla.manage`. Each copy is flagged "check this date" (REQ-SLA-012 AC3)."""

    async def go() -> Created:
        report = await holidays.copy_to_next_year(
            session, subject, list_id, body.year, source=source_of(request)
        )
        note.details = {"year": body.year, "created": len(report.created)}
        return Created(body=SlaHolidayImportOut.of(report))

    return await idempotency.run(body, go, status_code=status.HTTP_201_CREATED)


# --- policies and settings (WP-025 session 2) -------------------------------------------------

RecordTypeCode = Annotated[str, Path(pattern=r"^[a-z][a-z_]{1,29}$", examples=["incident"])]


class SlaTargetRow(BaseModel):
    """One row of a policy's target table: a priority (or all) and a kind of target."""

    model_config = ConfigDict(extra="forbid")

    kind: TargetKind
    priority: str | None = Field(
        default=None, max_length=30, description="A priority code; None: every priority."
    )
    amount: int | None = Field(
        default=None, ge=1, le=100_000, description="None: no target of this kind."
    )
    unit: TargetUnit = TargetUnit.HOURS
    source: CalendarSource | None = Field(
        default=CalendarSource.SITE,
        description="Where the calendar comes from. None (update rows only, D-224): the same "
        "calendar as the priority's resolution target.",
    )
    fixed_calendar_id: uuid.UUID | None = Field(
        default=None, description="Only with source `fixed`."
    )


class SlaRecipientIn(BaseModel):
    """Who an escalation level tells: a relative of the record, a person or a support group."""

    model_config = ConfigDict(extra="forbid")

    kind: RecipientKind
    id: uuid.UUID | None = Field(default=None, description="Only for `user` and `group`.")


class SlaActionIn(BaseModel):
    """What an escalation level does besides telling people (REQ-SLA-024)."""

    model_config = ConfigDict(extra="forbid")

    kind: ActionKind
    target_id: uuid.UUID | None = Field(
        default=None, description="The group or person to reassign to."
    )
    text: str | None = Field(default=None, max_length=2000, description="A private note.")
    group_id: uuid.UUID | None = Field(
        default=None,
        description="Reassign to a person: one of their groups, which the record moves to with "
        "them (D-154). Required when they are in several groups; filled in when in one.",
    )


class SlaLevelIn(BaseModel):
    """One escalation level: when (business time from the due moment or the warning point)."""

    model_config = ConfigDict(extra="forbid")

    kind: TargetKind
    anchor: Anchor = Anchor.DUE
    offset_seconds: int = Field(
        default=0,
        ge=-30 * 86400,
        le=30 * 86400,
        description="Business seconds; negative is before the anchor.",
    )
    recipients: list[SlaRecipientIn] = Field(default_factory=list, max_length=20)
    fallback: list[SlaRecipientIn] = Field(
        default_factory=list, max_length=20, description="When a relative is not set."
    )
    actions: list[SlaActionIn] = Field(default_factory=list, max_length=10)
    notify: bool = True


class SlaLevelOut(SlaLevelIn):
    """A stored level, numbered within its kind."""

    position: int

    @classmethod
    def of(cls, level: Level) -> "SlaLevelOut":
        """The API form of a level."""
        return cls(
            kind=level.kind,
            position=level.position,
            anchor=level.anchor,
            offset_seconds=level.offset_seconds,
            recipients=[
                SlaRecipientIn(kind=r.kind, id=uuid.UUID(r.id) if r.id else None)
                for r in level.recipients
            ],
            fallback=[
                SlaRecipientIn(kind=r.kind, id=uuid.UUID(r.id) if r.id else None)
                for r in level.fallback
            ],
            actions=[
                SlaActionIn(
                    kind=a.kind,
                    target_id=uuid.UUID(a.target_id) if a.target_id else None,
                    text=a.text,
                    group_id=uuid.UUID(a.group_id) if a.group_id else None,
                )
                for a in level.actions
            ],
            notify=level.notify,
        )


class SlaPolicyIn(BaseModel):
    """A new policy: placed above the default policy, last among the others."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    labels: dict[str, str] = Field(default_factory=dict)
    description: str | None = Field(default=None, max_length=2000)
    conditions: dict[str, Any] | None = Field(
        default=None, description="A filter DSL tree on the record type's fields; None: all."
    )
    enabled: bool = True
    pausing: list[TargetKind] = Field(
        default_factory=lambda: list(TargetKind),
        description="The targets an on-hold status pauses.",
    )
    site_ids: list[uuid.UUID] = Field(
        default_factory=list,
        max_length=200,
        description="REQ-SLA-007: the sites it is limited to; empty: tenant-wide.",
    )
    approval_pauses: bool | None = Field(
        default=None,
        description="REQ-SLA-017: a pending approval pauses the resolution clock; null: the "
        "record type's default (requests yes, others no).",
    )
    targets: list[SlaTargetRow] = Field(default_factory=list, max_length=200)
    levels: list[SlaLevelIn] = Field(
        default_factory=list, max_length=16, description="Escalation levels, in order per kind."
    )


class SlaPolicyPatch(BaseModel):
    """What to change (only what is sent); `targets` replaces the whole table."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    labels: dict[str, str] | None = None
    description: str | None = Field(default=None, max_length=2000)
    conditions: dict[str, Any] | None = None
    enabled: bool | None = None
    pausing: list[TargetKind] | None = None
    site_ids: list[uuid.UUID] | None = Field(default=None, max_length=200)
    approval_pauses: bool | None = None
    targets: list[SlaTargetRow] | None = Field(default=None, max_length=200)
    levels: list[SlaLevelIn] | None = Field(
        default=None, max_length=16, description="Replaces every escalation level."
    )


class SlaPolicyOut(BaseModel):
    """A policy in its place in the order, with its target table."""

    id: uuid.UUID
    record_type: str
    name: str
    labels: dict[str, str]
    description: str | None
    conditions: dict[str, Any] | None
    position: int
    fallback: bool = Field(description="The default policy: always last, applies to the rest.")
    enabled: bool
    pausing: list[TargetKind]
    site_ids: list[uuid.UUID] = Field(default_factory=list)
    approval_pauses: bool | None = None
    targets: list[SlaTargetRow]
    levels: list[SlaLevelOut] = Field(default_factory=list)
    never_matches: bool = Field(description="An earlier policy always wins (REQ-SLA-001).")
    can_manage: bool
    version: int

    @classmethod
    def of(cls, view: policies.PolicyView) -> "SlaPolicyOut":
        """The API form of a policy view."""
        p = view.policy
        return cls(
            id=p.id,
            record_type=p.record_type,
            name=p.name,
            labels=p.labels,
            description=p.description,
            conditions=p.conditions,
            position=p.position,
            fallback=p.fallback,
            enabled=p.enabled,
            pausing=[TargetKind(k) for k in p.pausing],
            site_ids=list(p.site_ids),
            approval_pauses=p.approval_pauses,
            targets=[
                SlaTargetRow(
                    kind=TargetKind(t.kind),
                    priority=t.priority,
                    amount=t.amount,
                    unit=TargetUnit(t.unit),
                    source=CalendarSource(t.source) if t.source else None,
                    fixed_calendar_id=t.fixed_calendar_id,
                )
                for t in view.targets
            ],
            levels=[SlaLevelOut.of(level) for level in view.levels],
            never_matches=view.never_matches,
            can_manage=view.can_manage,
            version=p.version,
        )


class SlaPolicyOrderIn(BaseModel):
    """Every policy except the default one, in the new order."""

    model_config = ConfigDict(extra="forbid")

    policy_ids: list[uuid.UUID] = Field(max_length=500)


class SlaSettingsOut(BaseModel):
    """A record type's SLA settings."""

    record_type: str
    warning_percent: int = Field(description="Warn when this share of the target has gone.")
    priority_rule: PriorityRule
    reopen_rule: ReopenRule
    full_sla: bool = Field(
        default=False,
        description="Problems: response targets and the full SLA apply too (D-140 Q3).",
    )
    item_policy_wins: bool = Field(
        default=True,
        description=(
            "Requests: the catalog item's SLA wins over the conditions; false, a matching"
            " condition policy wins (REQ-SLA-008)."
        ),
    )
    merge_takes_strictest: bool = Field(
        default=False,
        description="Incidents: a merge gives the survivor the earlier open resolution due date"
        " (REQ-SLA-030).",
    )
    version: int


class SlaSettingsPatch(BaseModel):
    """What to change (only what is sent)."""

    model_config = ConfigDict(extra="forbid")

    warning_percent: int | None = Field(default=None, ge=1, le=99)
    priority_rule: PriorityRule | None = None
    reopen_rule: ReopenRule | None = None
    full_sla: bool | None = None
    item_policy_wins: bool | None = None
    merge_takes_strictest: bool | None = None


def _policy_values(body: BaseModel) -> dict[str, Any]:
    values = {name: getattr(body, name) for name in body.model_fields_set}
    if values.get("targets") is not None:
        values["targets"] = [t.model_dump() for t in values["targets"]]
    if values.get("pausing") is not None:
        values["pausing"] = [k.value for k in values["pausing"]]
    if values.get("levels") is not None:
        values["levels"] = [level.model_dump(mode="json") for level in values["levels"]]
    return values


def _settings_out(row: SlaSettings) -> SlaSettingsOut:
    return SlaSettingsOut(
        record_type=row.record_type,
        warning_percent=row.warning_percent,
        priority_rule=PriorityRule(row.priority_rule),
        reopen_rule=ReopenRule(row.reopen_rule),
        full_sla=row.full_sla,
        item_policy_wins=row.item_policy_wins,
        merge_takes_strictest=row.merge_takes_strictest,
        version=row.version,
    )


@router.get("/record-types/{record_type}/policies", summary="SLA policies of a record type")
async def list_policies(
    record_type: RecordTypeCode, session: TenantSession, subject: Viewer
) -> list[SlaPolicyOut]:
    """In order; the first enabled one whose conditions match applies, else the default."""
    views = await policies.list_policies(session, subject, record_type)
    return [SlaPolicyOut.of(v) for v in views]


@router.post(
    "/record-types/{record_type}/policies",
    summary="Create an SLA policy",
    status_code=status.HTTP_201_CREATED,
    response_model=SlaPolicyOut,
)
async def create_policy(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    record_type: RecordTypeCode,
    body: SlaPolicyIn,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    idempotency: Idempotency,
    note: Annotated[AuditNote, audited("sla.policy_created", object_type="sla_policy")],
) -> Response:
    """Needs `sla.manage`. Placed last, above the default policy."""
    note.skip = True

    async def go() -> Created:
        view = await policies.create_policy(
            session,
            subject,
            record_type,
            _policy_values(body) | {"labels": body.labels},
            source=source_of(request),
        )
        note.skip = False
        note.object_id = str(view.policy.id)
        note.details = {"record_type": record_type}
        out = SlaPolicyOut.of(view)
        return Created(body=out, headers={"ETag": f'"{out.version}"'})

    return await idempotency.run(body, go, status_code=status.HTTP_201_CREATED)


@router.put(
    "/record-types/{record_type}/policies/order",
    summary="Reorder the SLA policies",
    dependencies=[
        audited("sla.policies_reordered", object_type="sla_policy", detail_params=("record_type",))
    ],
)
async def reorder_policies(
    record_type: RecordTypeCode,
    body: SlaPolicyOrderIn,
    session: TenantSession,
    subject: Viewer,
    request: Request,
) -> list[SlaPolicyOut]:
    """Needs `sla.manage`. Every policy but the default, each once (else 422)."""
    views = await policies.reorder_policies(
        session, subject, record_type, body.policy_ids, source=source_of(request)
    )
    return [SlaPolicyOut.of(v) for v in views]


@router.get("/policies/{policy_id}", summary="One SLA policy")
async def get_policy(
    policy_id: uuid.UUID, session: TenantSession, subject: Viewer, response: Response
) -> SlaPolicyOut:
    """A policy with its target table."""
    view = await policies.get_policy(session, subject, policy_id)
    set_etag(response, view.policy.version)
    return SlaPolicyOut.of(view)


@router.patch(
    "/policies/{policy_id}",
    summary="Change an SLA policy",
    responses=CONFLICT,
    dependencies=[
        audited("sla.policy_changed", object_type="sla_policy", object_param="policy_id")
    ],
)
async def update_policy(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    policy_id: uuid.UUID,
    body: SlaPolicyPatch,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    response: Response,
) -> SlaPolicyOut:
    """Needs `sla.manage` and If-Match. The default policy keeps no conditions, stays on."""
    view = await policies.update_policy(
        session,
        subject,
        policy_id,
        _policy_values(body),
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, view.policy.version)
    return SlaPolicyOut.of(view)


@router.get("/policies/{policy_id}/history", summary="An SLA policy's versions, newest first")
async def policy_history(
    policy_id: uuid.UUID, session: TenantSession, subject: Viewer
) -> ConfigHistoryOut:
    """Needs `sla.manage`: who changed it, when, and which parts (REQ-RUL-026)."""
    _, _, history = await policies.policy_versions(session, subject, policy_id)
    return history_out(history)


@router.get(
    "/policies/{policy_id}/history/{version}",
    summary="A version of an SLA policy, against today's",
)
async def policy_history_version(
    policy_id: uuid.UUID, version: int, session: TenantSession, subject: Viewer
) -> ConfigVersionDetailOut:
    """Needs `sla.manage`: its content, and each part where today's differs (AC1)."""
    row, current, history = await policies.policy_versions(session, subject, policy_id)
    return detail_out(history, version, current=current, current_version=row.version)


@router.post(
    "/policies/{policy_id}/history/{version}/restore",
    summary="Bring back a version of an SLA policy",
    responses=CONFLICT,
)
async def restore_policy(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    policy_id: uuid.UUID,
    version: int,
    expected: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    response: Response,
    note: Annotated[
        AuditNote,
        audited("sla.policy_restored", object_type="sla_policy", object_param="policy_id"),
    ],
) -> SlaPolicyOut:
    """Needs `sla.manage` and If-Match; checked as any change is today (REQ-RUL-026 AC2)."""
    view = await policies.restore_policy(
        session,
        subject,
        policy_id,
        version,
        expected_version=expected,
        source=source_of(request),
    )
    note.details = {
        "restored_version": version,
        "version": view.policy.version,
        "unchanged": view.policy.version == expected,  # lane B: nothing differed, nothing saved
    }
    set_etag(response, view.policy.version)
    return SlaPolicyOut.of(view)


@router.delete(
    "/policies/{policy_id}",
    summary="Delete an SLA policy",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=CONFLICT,
    dependencies=[
        audited("sla.policy_deleted", object_type="sla_policy", object_param="policy_id")
    ],
)
async def delete_policy(
    policy_id: uuid.UUID,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    request: Request,
) -> None:
    """Needs `sla.manage`. Never the default policy (409). Records keep their targets."""
    await policies.delete_policy(
        session, subject, policy_id, expected_version=version, source=source_of(request)
    )


@router.get("/record-types/{record_type}/settings", summary="SLA settings of a record type")
async def get_settings(
    record_type: RecordTypeCode, session: TenantSession, subject: Viewer, response: Response
) -> SlaSettingsOut:
    """The warning point and what a priority change and a reopen do."""
    row = await policies.get_settings(session, subject, record_type)
    set_etag(response, row.version)
    return _settings_out(row)


@router.patch(
    "/record-types/{record_type}/settings",
    summary="Change the SLA settings",
    responses=CONFLICT,
    dependencies=[
        audited("sla.settings_changed", object_type="sla_settings", detail_params=("record_type",))
    ],
)
async def update_settings(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    record_type: RecordTypeCode,
    body: SlaSettingsPatch,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    response: Response,
) -> SlaSettingsOut:
    """Needs `sla.manage` and If-Match."""
    values = {k: getattr(body, k) for k in body.model_fields_set if getattr(body, k) is not None}
    row = await policies.update_settings(
        session, subject, record_type, values, expected_version=version, source=source_of(request)
    )
    set_etag(response, row.version)
    return _settings_out(row)


# --- sites (REQ-SLA-007, WP-048a S1) ---------------------------------------------------------

SiteMode = Literal["tenant", "own", "copy"]


class SlaSiteModeOut(BaseModel):
    """Whether a site uses the tenant-wide SLA policies, its own, or its own copy (REQ-SLA-007).

    `own` and `copy` check the site's policies first, then the tenant-wide ones. `copy` made
    independent copies when chosen (AC2). Version 0: never set (tenant-wide).
    """

    site_id: uuid.UUID
    mode: SiteMode
    own_policies: int = Field(description="Policies limited to this site.")
    version: int


class SlaSiteModeIn(BaseModel):
    """The site's new mode."""

    model_config = ConfigDict(extra="forbid")

    mode: SiteMode


def _site_out(view: sites.SiteModeView) -> SlaSiteModeOut:
    return SlaSiteModeOut(
        site_id=view.site_id,
        mode=view.mode,  # type: ignore[arg-type]  # checked codes (the table's CHECK)
        own_policies=view.own_policies,
        version=view.version,
    )


@router.get("/sites/{site_id}", summary="A site's SLA policies mode")
async def get_site_mode(
    site_id: uuid.UUID, session: TenantSession, subject: Viewer, response: Response
) -> SlaSiteModeOut:
    """Tenant-wide, its own, or its own copy (REQ-SLA-007)."""
    view = await sites.get_mode(session, subject, site_id)
    set_etag(response, view.version)
    return _site_out(view)


@router.put(
    "/sites/{site_id}",
    summary="Set a site's SLA policies mode",
    responses=CONFLICT,
    dependencies=[audited("sla.site_mode_changed", object_type="site", object_param="site_id")],
)
async def set_site_mode(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    site_id: uuid.UUID,
    body: SlaSiteModeIn,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    request: Request,
    response: Response,
) -> SlaSiteModeOut:
    """Needs `sla.manage` and If-Match (0 the first time); `copy` copies the tenant-wide ones."""
    view = await sites.set_mode(
        session,
        subject,
        site_id,
        body.mode,
        expected_version=version,
        source=source_of(request),
    )
    set_etag(response, view.version)
    return _site_out(view)


# --- breach reasons and the escalation-message switch (REQ-SLA-021, -026) --------------------


class SlaBreachReasonOut(BaseModel):
    """One breach reason (labels per language); a disabled one still names old records'."""

    id: uuid.UUID
    labels: dict[str, str]
    enabled: bool
    position: int
    version: int


class SlaBreachReasonIn(BaseModel):
    """A new reason (English at least)."""

    model_config = ConfigDict(extra="forbid")

    labels: dict[str, str]
    enabled: bool = True


class SlaBreachReasonPatch(BaseModel):
    """What to change; a reason is disabled, never deleted (AC2)."""

    model_config = ConfigDict(extra="forbid")

    labels: dict[str, str] | None = None
    enabled: bool | None = None
    position: int | None = Field(default=None, ge=0, le=1000)


class SlaTenantSettingsOut(BaseModel):
    """Tenant-wide SLA settings: ask for breach reasons; the escalation-message switch."""

    ask_breach_reason: bool = Field(description="REQ-SLA-021: off by default.")
    escalations_paused_until: datetime | None = Field(
        description="REQ-SLA-026: messages paused until then (ends on its own); null: on."
    )
    escalations_pause_reason: str | None
    escalations_paused_by: uuid.UUID | None
    version: int


class SlaTenantSettingsPatch(BaseModel):
    """What to change. Pausing needs a reason and an end time within 30 days; null resumes."""

    model_config = ConfigDict(extra="forbid")

    ask_breach_reason: bool | None = None
    escalations_paused_until: datetime | None = None
    escalations_pause_reason: str | None = Field(default=None, max_length=500)


class SlaRecordBreachReasonIn(BaseModel):
    """The reason for a record's breach (an enabled one)."""

    model_config = ConfigDict(extra="forbid")

    reason_id: uuid.UUID


def _reason_out(row: Any) -> SlaBreachReasonOut:  # noqa: ANN401 - the ORM row
    return SlaBreachReasonOut(
        id=row.id,
        labels=dict(row.labels),
        enabled=row.enabled,
        position=row.position,
        version=row.version,
    )


def _tenant_settings_out(row: Any) -> SlaTenantSettingsOut:  # noqa: ANN401 - the ORM row
    return SlaTenantSettingsOut(
        ask_breach_reason=bool(row.ask_breach_reason),
        escalations_paused_until=row.escalations_paused_until,
        escalations_pause_reason=row.escalations_pause_reason,
        escalations_paused_by=row.escalations_paused_by,
        version=row.version or 0,
    )


@router.get("/breach-reasons", summary="Breach reasons")
async def list_breach_reasons(session: TenantSession, subject: Viewer) -> list[SlaBreachReasonOut]:
    """In order; disabled ones too (they name old records' reasons)."""
    return [_reason_out(r) for r in await breach.reasons(session, subject)]


@router.post(
    "/breach-reasons",
    summary="Add a breach reason",
    status_code=status.HTTP_201_CREATED,
    response_model=SlaBreachReasonOut,
    dependencies=[audited("sla.breach_reason_added", object_type="sla_breach_reason")],
)
async def add_breach_reason(
    body: SlaBreachReasonIn, session: TenantSession, subject: Viewer, idempotency: Idempotency
) -> Response:
    """Needs `sla.manage`; Idempotency-Key."""

    async def run() -> Created:
        row = await breach.add_reason(session, subject, body.model_dump())
        return Created(body=_reason_out(row), headers={"ETag": f'"{row.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@router.patch(
    "/breach-reasons/{reason_id}",
    summary="Change a breach reason",
    responses=CONFLICT,
    dependencies=[
        audited(
            "sla.breach_reason_changed", object_type="sla_breach_reason", object_param="reason_id"
        )
    ],
)
async def change_breach_reason(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    reason_id: uuid.UUID,
    body: SlaBreachReasonPatch,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    response: Response,
) -> SlaBreachReasonOut:
    """Needs `sla.manage` and If-Match."""
    row = await breach.change_reason(
        session,
        subject,
        reason_id,
        body.model_dump(exclude_unset=True),
        expected_version=version,
    )
    set_etag(response, row.version)
    return _reason_out(row)


@router.get("/settings", summary="Tenant-wide SLA settings")
async def get_tenant_settings(
    session: TenantSession, subject: Viewer, response: Response
) -> SlaTenantSettingsOut:
    """Breach reasons asked or not; the escalation-message switch (version 0: never saved)."""
    del subject
    row = await breach.settings(session)
    set_etag(response, row.version or 0)
    return _tenant_settings_out(row)


@router.patch(
    "/settings",
    summary="Change the tenant-wide SLA settings",
    responses=CONFLICT,
)
async def change_tenant_settings(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    body: SlaTenantSettingsPatch,
    version: ExpectedVersion,
    session: TenantSession,
    subject: Viewer,
    response: Response,
    note: Annotated[AuditNote, audited("sla.tenant_settings_changed", object_type="sla_settings")],
) -> SlaTenantSettingsOut:
    """Needs `sla.manage` and If-Match. Pausing or resuming messages is audited with its reason."""
    sent = body.model_dump(exclude_unset=True)
    row = await breach.change_settings(
        session, subject, sent, expected_version=version, now=datetime.now(UTC)
    )
    note.details = {
        "changed_fields": sorted(sent),
        **(
            {"escalations_pause_reason": row.escalations_pause_reason}
            if "escalations_paused_until" in sent
            else {}
        ),
    }
    set_etag(response, row.version)
    return _tenant_settings_out(row)


# --- re-applying a policy's new version (WP-048a S2; REQ-SLA-031) ------------------------------


ReapplyStatus = Literal["queued", "running", "done", "failed"]
# Why a job failed: the asking admin lost sla.manage or left, or an error (lane B, #757).
ReapplyFailure = Literal["rights_lost", "read_only", "error"]


class SlaReapplyJobOut(BaseModel):
    """A re-apply job: counts only (the records are named in each one's own history)."""

    id: uuid.UUID
    record_type: str
    policy_id: uuid.UUID
    policy_version: int = Field(description="The version the records were moved to.")
    status: ReapplyStatus
    total: int
    processed: int
    done_count: int = Field(description="Records re-applied.")
    skipped_count: int = Field(description="Records closed, trashed or gone since it was asked.")
    created_at: datetime
    finished_at: datetime | None
    failure_code: ReapplyFailure | None = Field(
        default=None, description="Why a failed job stopped; None unless failed."
    )
    version: int


class SlaReapplyIn(BaseModel):
    """Nothing to choose: the policy's current version, to its open records on older ones."""

    model_config = ConfigDict(extra="forbid")


def _job_out(row: SlaReapplyJob) -> SlaReapplyJobOut:
    return SlaReapplyJobOut(
        id=row.id,
        record_type=row.record_type,
        policy_id=row.policy_id,
        policy_version=row.policy_version,
        status=cast("ReapplyStatus", row.status),
        total=row.total,
        processed=row.processed,
        done_count=row.done_count,
        skipped_count=row.skipped_count,
        created_at=row.created_at,
        finished_at=row.finished_at,
        failure_code=cast("ReapplyFailure | None", row.failure_code),
        version=row.version,
    )


@router.post(
    "/record-types/{record_type}/policies/{policy_id}/reapply",
    summary="Re-apply a policy to its open records",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=SlaReapplyJobOut,
    dependencies=[
        audited("sla.policy_reapplied", object_type="sla_policy", object_param="policy_id")
    ],
)
async def reapply_policy(  # noqa: PLR0913, PLR0917 - the path, body and request context
    record_type: str,
    policy_id: uuid.UUID,
    body: SlaReapplyIn,
    session: TenantSession,
    subject: Viewer,
    idempotency: Idempotency,
) -> Response:
    """Needs `sla.manage`; Idempotency-Key. A background job; progress on the person's channel."""

    async def run() -> Created:
        row = await reapply.start(session, subject, record_type, policy_id)
        return Created(body=_job_out(row))

    return await idempotency.run(body, run, status_code=status.HTTP_202_ACCEPTED)


class SlaReapplyCountOut(BaseModel):
    """What a re-apply would do now; nothing is started."""

    open_records: int = Field(description="Open records on an older version of the policy.")
    policy_version: int = Field(description="The version they would move to.")


@router.get(
    "/record-types/{record_type}/policies/{policy_id}/reapply-count",
    summary="How many open records a re-apply would move",
)
async def reapply_count(
    record_type: str, policy_id: uuid.UUID, session: TenantSession, subject: Viewer
) -> SlaReapplyCountOut:
    """Needs `sla.manage`. For the confirmation before re-applying; changes nothing."""
    found, version = await reapply.count(session, subject, record_type, policy_id)
    return SlaReapplyCountOut(open_records=found, policy_version=version)


@router.get("/reapply-jobs/{job_id}", summary="A re-apply job")
async def read_reapply_job(
    job_id: uuid.UUID, session: TenantSession, subject: Viewer
) -> SlaReapplyJobOut:
    """Its counts while it runs and after (needs `sla.manage`)."""
    return _job_out(await reapply.job(session, subject, job_id))


# --- test which SLA would apply (WP-048a; REQ-SLA-032) -------------------------------------------


class SlaPolicyTestIn(BaseModel):
    """An existing record, or sample values; and the start to work the dates out from."""

    model_config = ConfigDict(extra="forbid")

    record: str | None = Field(
        default=None, max_length=80, description='A record\'s ID or display ID, e.g. "INC-12".'
    )
    values: dict[str, Any] | None = Field(
        default=None, description="Sample values of the type's condition fields, and priority."
    )
    start: datetime | None = Field(default=None, description="Now when left out.")

    @model_validator(mode="after")
    def _one_source(self) -> "SlaPolicyTestIn":
        if (self.record is None) == (self.values is None):
            msg = "give either a record or sample values"
            raise ValueError(msg)
        return self


class SlaPolicyTestCheckedOut(BaseModel):
    """One policy checked, in order, and the outcome (AC2)."""

    policy_id: uuid.UUID
    name: str
    labels: dict[str, str]
    outcome: Literal["matched", "conditions_not_met", "fallback"]


class SlaPolicyTestLevelOut(BaseModel):
    """When one escalation level would run (None: never, for this test)."""

    position: int
    at: datetime | None


class SlaPolicyTestTargetOut(BaseModel):
    """One target's due moment and its levels, with the calendar's zone (AC1)."""

    kind: str
    due_at: datetime | None
    zone: str
    levels: list[SlaPolicyTestLevelOut]


class SlaPolicyTestOut(BaseModel):
    """What a save at `start` would do. Nothing was saved or sent (AC3)."""

    start: datetime
    policy_id: uuid.UUID | None
    policy_name: str | None
    policy_labels: dict[str, str]
    policy_version: int | None
    chosen_by: str | None = Field(description="catalog_item, conditions or default.")
    checked: list[SlaPolicyTestCheckedOut]
    targets: list[SlaPolicyTestTargetOut]


@router.post(
    "/record-types/{record_type}/policies/test",
    summary="Test which SLA would apply",
    responses=RESPONSES,
)
async def test_policy(
    record_type: str, body: SlaPolicyTestIn, session: TenantSession, subject: Viewer
) -> SlaPolicyTestOut:
    """Needs `sla.manage`. The same choice a save makes; nothing is saved or sent (REQ-SLA-032)."""
    found = await policy_check.which_policy(
        session,
        subject,
        record_type,
        start=body.start or datetime.now(UTC),
        record=body.record,
        values=body.values,
    )
    return SlaPolicyTestOut(
        start=found.start,
        policy_id=found.policy_id,
        policy_name=found.policy_name,
        policy_labels=dict(found.policy_labels),
        policy_version=found.policy_version,
        chosen_by=found.chosen_by,
        checked=[
            SlaPolicyTestCheckedOut(
                policy_id=c.policy_id,
                name=c.name,
                labels=dict(c.labels),
                outcome=c.outcome,  # type: ignore[arg-type]  # the domain's three codes
            )
            for c in found.checked
        ],
        targets=[
            SlaPolicyTestTargetOut(
                kind=t.kind,
                due_at=t.due_at,
                zone=t.zone,
                levels=[SlaPolicyTestLevelOut(position=lv.position, at=lv.at) for lv in t.levels],
            )
            for t in found.targets
        ],
    )
