"""Event contracts published by the analytics module (WP-035; docs/architecture/events.md).

Payloads carry IDs and changed field names only, never report names or definitions
(architecture.md §8.2).
"""

import uuid
from datetime import datetime
from typing import ClassVar

from app.shared.events import DomainEvent


class ReportSaved(DomainEvent):
    """A saved report was created or changed (`changed_fields` empty on create)."""

    event_type: ClassVar[str] = "analytics.report.saved"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "report"

    report_id: uuid.UUID
    owner_id: uuid.UUID
    folder_id: uuid.UUID | None
    created: bool
    changed_fields: list[str]


class ReportDeleted(DomainEvent):
    """A saved report was deleted (soft)."""

    event_type: ClassVar[str] = "analytics.report.deleted"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "report"

    report_id: uuid.UUID
    owner_id: uuid.UUID
    folder_id: uuid.UUID | None


class ReportFolderSaved(DomainEvent):
    """A shared folder was created or renamed."""

    event_type: ClassVar[str] = "analytics.report_folder.saved"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "report_folder"

    folder_id: uuid.UUID
    created: bool


class ReportFolderDeleted(DomainEvent):
    """A shared folder was deleted; its reports moved to `moved_to` (None: their owners' own)."""

    event_type: ClassVar[str] = "analytics.report_folder.deleted"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "report_folder"

    folder_id: uuid.UUID
    moved_to: uuid.UUID | None


class ReportSettingsChanged(DomainEvent):
    """The tenant's report settings changed (week start, limits)."""

    event_type: ClassVar[str] = "analytics.report_settings.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "report_settings"

    changed_fields: list[str]


class ReportExportRequested(DomainEvent):
    """Someone asked for a report export; the worker builds it."""

    event_type: ClassVar[str] = "analytics.report_export.requested"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "report_export"

    export_id: uuid.UUID
    requested_by: uuid.UUID


class ReportExportFinished(DomainEvent):
    """An export is ready or failed (`problem` says why)."""

    event_type: ClassVar[str] = "analytics.report_export.finished"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "report_export"

    export_id: uuid.UUID
    requested_by: uuid.UUID
    status: str
    problem: str | None


class ReportScheduleSaved(DomainEvent):
    """A schedule was created, changed, paused, resumed or deleted."""

    event_type: ClassVar[str] = "analytics.report_schedule.saved"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "report_schedule"

    schedule_id: uuid.UUID
    owner_id: uuid.UUID
    status: str
    changed_fields: list[str]


class ReportScheduleDue(DomainEvent):
    """A schedule's time came; the worker sends it."""

    event_type: ClassVar[str] = "analytics.report_schedule.due"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "report_schedule"

    schedule_id: uuid.UUID
    run_at: datetime


class ReportScheduleRan(DomainEvent):
    """A run finished: how many recipients got it, and why a failed run failed."""

    event_type: ClassVar[str] = "analytics.report_schedule.ran"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "report_schedule"

    schedule_id: uuid.UUID
    owner_id: uuid.UUID
    result: str
    sent: int
    failed: int
    paused: bool


class ReportScheduleRecipientsSkipped(DomainEvent):
    """A run left out recipients who may not see a field the report uses (ADR-047 §5).

    Raised only when someone was skipped, so the owner's notice never fires on an ordinary run.
    IDs and field codes only (rule c): the notice names people and labels fields for the owner,
    never a value. One per run: `ran_at` is the run's time (schedules keep no run table).
    """

    event_type: ClassVar[str] = "analytics.report_schedule.recipients_skipped"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "report_schedule"

    schedule_id: uuid.UUID
    owner_id: uuid.UUID
    ran_at: datetime
    entity: str  # the report's entity, e.g. "incident" (names its fields for the owner)
    skipped: list[uuid.UUID]
    fields: list[str]  # the withheld fields' codes, e.g. "custom.<key>"


class DashboardSaved(DomainEvent):
    """A dashboard was created or changed (`changed_fields` empty on create).

    `was_shared`: it was shared before this change, so its former viewers must hear of it
    (un-sharing closes it on their screens, REQ-DSH-028 AC2).
    """

    event_type: ClassVar[str] = "analytics.dashboard.saved"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "dashboard"

    dashboard_id: uuid.UUID
    owner_id: uuid.UUID
    shared: bool
    was_shared: bool
    # D-152: a group dashboard (or one just moved out of a group); its members must hear of it.
    group_id: uuid.UUID | None = None
    was_group: bool = False
    created: bool
    changed_fields: list[str]


class DashboardDeleted(DomainEvent):
    """A dashboard was deleted (soft)."""

    event_type: ClassVar[str] = "analytics.dashboard.deleted"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "dashboard"

    dashboard_id: uuid.UUID
    owner_id: uuid.UUID
    shared: bool
    group_id: uuid.UUID | None = None  # D-152: its group's members must see it go


class DashboardHomeChanged(DomainEvent):
    """A role's default home dashboard changed (its holders' home pages follow)."""

    event_type: ClassVar[str] = "analytics.dashboard_home.changed"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "role"

    role_key: str


class ReportEmailRequested(DomainEvent):
    """Someone emailed a report now (REQ-RPT-057); the worker sends each recipient their copy.

    Codes and IDs, and the sender's optional note (it goes into the mails as written).
    """

    event_type: ClassVar[str] = "analytics.report_email.requested"
    schema_version: ClassVar[int] = 1
    aggregate_type: ClassVar[str] = "report_email"

    email_id: uuid.UUID
    owner_id: uuid.UUID
    report_ref: str
    title: str | None
    format: str
    content: str
    time_zone: str
    message: str | None
    recipient_users: list[uuid.UUID]
    recipient_groups: list[uuid.UUID]


EVENTS: tuple[type[DomainEvent], ...] = (
    ReportSaved,
    ReportDeleted,
    ReportFolderSaved,
    ReportFolderDeleted,
    ReportSettingsChanged,
    ReportExportRequested,
    ReportExportFinished,
    ReportScheduleSaved,
    ReportScheduleDue,
    ReportScheduleRan,
    ReportScheduleRecipientsSkipped,
    ReportEmailRequested,
    DashboardSaved,
    DashboardDeleted,
    DashboardHomeChanged,
)
