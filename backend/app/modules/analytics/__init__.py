"""Analytics module (architecture.md §6.1, §6.10; WP-035, ADR-033): the reporting engine.

Reports run over reporting sources that the owning modules register (`app/shared/reporting`):
each source is the module's own scope-filtered list query, so a report shows only records the
viewer could list. Queries run read-only as `supportx_report` on their own small pool with a
statement time limit. Built-in reports ship as definitions in code; saved reports, shared
folders and favourites are tables of this module.

No module-wide licence feature: each run checks the feature of the entity it reports on.

Dashboards (WP-036) are part of this module: widgets are report definitions.

Public interface for other modules: none yet.
"""

from fastapi import FastAPI

from app.core.authorization import PermissionSpec, Scope
from app.core.database import Database
from app.core.modules import ModuleSpec
from app.modules.analytics.api.dashboards import router as dashboards_router
from app.modules.analytics.api.routes import REPORTING_DB_STATE, SLOTS_STATE, router
from app.modules.analytics.domain.people import VIEW_PEOPLE_MEASURES
from app.modules.analytics.events import EVENTS
from app.modules.analytics.service import (
    capabilities,
    dashboards,
    person_data,
    schedule_notifications,
)
from app.modules.analytics.service import schedules as schedules_service
from app.modules.analytics.service.exports import EXPORT
from app.modules.analytics.service.jobs import (
    on_email_requested,
    on_export_requested,
    on_schedule_due,
    set_subject_loader,
)
from app.modules.analytics.service.library import CREATE, MANAGE_FOLDERS, VIEW
from app.modules.analytics.service.realtime import ROUTES
from app.modules.analytics.service.runner import TenantSlots
from app.modules.analytics.service.schedules import SCHEDULE, due_sweep
from app.modules.identity_access import subject_for
from app.shared.events import ConsumerSpec
from app.shared.schedules import ScheduleSpec
from app.shared.tenants import Keep, PausedCategory, Skip

_NOT_OWN: tuple[Scope, ...] = ("all", "site", "group")
_OWN: tuple[Scope, ...] = ("own",)

# reports.view moved here from identity_access's reserved list (it was reserved for this module).
# Managing shared folders stays with admins (and custom roles) until the product owner says
# otherwise; admins hold every permission.
PERMISSIONS = (
    PermissionSpec(
        VIEW,
        None,
        _NOT_OWN,
        defaults=(
            ("technician", "all"),
            ("service_desk_manager", "all"),
            ("site_admin", "site"),
            ("report_viewer", "all"),
        ),
    ),
    PermissionSpec(
        CREATE, None, _OWN, defaults=(("technician", "own"), ("service_desk_manager", "own"))
    ),
    PermissionSpec(MANAGE_FOLDERS, None, ("all",)),
    PermissionSpec(
        EXPORT,
        None,
        ("all",),
        defaults=(("technician", "all"), ("service_desk_manager", "all"), ("report_viewer", "all")),
    ),
    # Scheduling mails reports to people: administrators by default (custom roles may add it).
    PermissionSpec(SCHEDULE, None, ("all",), defaults=(("service_desk_manager", "all"),)),
    # Dashboards (WP-036, REQ-DSH-029): technicians make their own; sharing with everyone and
    # setting role homes are for administrators by default.
    PermissionSpec(
        dashboards.CREATE,
        None,
        _OWN,
        defaults=(("technician", "own"), ("service_desk_manager", "own")),
    ),
    PermissionSpec(dashboards.SHARE, None, ("all",), defaults=(("service_desk_manager", "all"),)),
    PermissionSpec(dashboards.MANAGE_DEFAULTS, None, ("all",)),
    PermissionSpec("config.reports", None, ("all",)),
    # REQ-DSH-040: measures about one named person (SLA, times, outcomes per technician).
    # Group managers for their own groups' records by default; everyone sees their own.
    PermissionSpec(
        VIEW_PEOPLE_MEASURES,
        None,
        ("all", "group"),
        defaults=(("service_desk_manager", "group"),),
    ),
)


# The worker rebuilds the requester's permissions exactly as the API does (lane B, #82).
set_subject_loader(subject_for)


async def _startup(app: FastAPI) -> None:
    settings = app.state.settings
    setattr(app.state, REPORTING_DB_STATE, Database.reporting_from_settings(settings))
    setattr(app.state, SLOTS_STATE, TenantSlots(settings.report_concurrent_per_tenant))


async def _shutdown(app: FastAPI) -> None:
    database: Database | None = getattr(app.state, REPORTING_DB_STATE, None)
    if database is not None:
        await database.dispose()


module = ModuleSpec(
    name="analytics",
    routers=[router, dashboards_router],
    events=EVENTS,
    permissions=PERMISSIONS,
    realtime=ROUTES,
    consumers=[
        ConsumerSpec(
            name="analytics__export",
            event_types=("analytics.report_export.requested",),
            handler=on_export_requested,
            ack_wait_seconds=900,
            # Read-only users "can view and export their data" (architecture.md §13): an export a
            # person asked for runs (the coordinator, D-201); only scheduled reports pause.
            when_read_only=Keep("D-201: viewing and exporting keep running"),
        ),
        ConsumerSpec(
            name="analytics__report_schedule",
            event_types=("analytics.report_schedule.due",),
            handler=on_schedule_due,
            ack_wait_seconds=900,
            when_read_only=Skip(PausedCategory.REPORTS),  # D-201: scheduled reports pause
        ),
        # A report emailed now (REQ-RPT-057): the same per-recipient sending as a schedule's run.
        ConsumerSpec(
            name="analytics__report_email",
            event_types=("analytics.report_email.requested",),
            handler=on_email_requested,
            ack_wait_seconds=900,
            when_read_only=Skip(PausedCategory.REPORTS),  # D-201: reports pause
        ),
    ],
    schedules=[
        ScheduleSpec(
            "analytics__report_schedules",
            60,
            due_sweep,
            when_read_only=schedules_service.SCHEDULES_WHEN_READ_ONLY,
        ),
        ScheduleSpec(
            "analytics__exports_stalled",
            60,
            schedules_service.stalled_sweep,
            when_read_only=schedules_service.STALLED_WHEN_READ_ONLY,
        ),
        # The worker says it can make PDFs; the export dialog offers PDF only then (QA6-RPT-01).
        ScheduleSpec(
            "analytics__pdf_heartbeat",
            60,
            capabilities.pdf_heartbeat,
            when_read_only=Keep("D-201: housekeeping keeps running"),
        ),
    ],
    on_startup=[_startup],
    on_shutdown=[_shutdown],
)

# A schedule's owner hears when a run left recipients out (ADR-047 §5): at import, so the
# consumers worker has it without the API's startup hooks.
schedule_notifications.register()

__all__ = ["module"]

# GDPR erasure (ADR-052): analytics' two ports; the job refuses to run without them.
person_data.register()
