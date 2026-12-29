"""Work items module (architecture.md §6.1, §6.2; WP-020; ADR-026).

The one engine for every ticket-like record. A type (incident now; service request, problem,
change and release later) is a registry entry in `domain/types.py` with its own API path, licence
feature and permission namespace, served by the same services, tables and realtime channels.

Licensing: no module-wide feature; each type's router is guarded by its own feature
(`router_features`: `incident` for incidents), so a plan with problems but not changes gets
exactly those routes.

Public interface for other modules: none yet (notes, tasks, links and the SLA module will use
the work item service through here in WP-020b+). Files (WP-022): the module answers the files
service's access questions for records, replies and notes (`service/file_access.py`), registered
at startup.
"""

import uuid

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.authorization import PermissionSpec
from app.core.modules import ModuleSpec
from app.modules.ai import (
    register_conversation_source,
    register_embedding_source,
    register_record_access,
    register_requested_records,
    register_visible_ids,
    unregister_conversation_source,
    unregister_embedding_source,
    unregister_record_access,
    unregister_visible_ids,
)
from app.modules.assets import register_linked_records, register_ticket_requesters
from app.modules.cmdb import register_ci_linked_records, register_ci_links, register_open_counts
from app.modules.identity_access import SERVICE_DESK_MANAGER
from app.modules.organization import register_cost_centre_usage
from app.modules.procurement import register_vendor_usage
from app.modules.work_items.api.access_routes import build_access_router
from app.modules.work_items.api.approval_settings_routes import router as approval_settings_router
from app.modules.work_items.api.change_board_routes import router as change_board_router
from app.modules.work_items.api.change_child_routes import router as change_child_router
from app.modules.work_items.api.change_window_routes import (
    calendar_router as change_calendar_router,
)
from app.modules.work_items.api.change_window_routes import (
    change_router as change_window_change_router,
)
from app.modules.work_items.api.change_window_routes import (
    release_calendar_router,
)
from app.modules.work_items.api.change_window_routes import (
    release_router as release_window_router,
)
from app.modules.work_items.api.change_window_routes import router as change_window_router
from app.modules.work_items.api.checklist_routes import my_reminders_router
from app.modules.work_items.api.delegation_routes import router as delegation_router
from app.modules.work_items.api.draft_routes import router as draft_router
from app.modules.work_items.api.notify_links import public_router as notify_links_router
from app.modules.work_items.api.parts_routes import my_tasks_router, my_timers_router
from app.modules.work_items.api.portal_change_routes import router as portal_change_router
from app.modules.work_items.api.portal_home_routes import router as portal_home_router
from app.modules.work_items.api.portal_request_routes import router as portal_request_router
from app.modules.work_items.api.portal_routes import router as portal_router
from app.modules.work_items.api.portal_task_routes import router as portal_task_router
from app.modules.work_items.api.repeat_routes import router as repeat_router
from app.modules.work_items.api.routes import build_router
from app.modules.work_items.api.subject_approval_routes import router as subject_approval_router
from app.modules.work_items.api.survey_answer_routes import portal_router as survey_portal_router
from app.modules.work_items.api.survey_answer_routes import public_router as survey_link_router
from app.modules.work_items.api.survey_routes import router as survey_router
from app.modules.work_items.domain.closure import OpenItem, OpenWorkKind
from app.modules.work_items.domain.external_problems import (
    ExternalProblemRefused,
    ExternalRecordRef,
    ExternalSource,
)
from app.modules.work_items.domain.types import (
    CHANGE,
    INCIDENT,
    PERMISSION_TYPES,
    PROBLEM,
    RELEASE,
    SERVICE_REQUEST,
    TYPES,
)
from app.modules.work_items.events import EVENTS
from app.modules.work_items.service import (
    ai_sources,
    approval_mail,
    asset_links,
    audit_subtype,
    bulk,
    change_notifications,
    change_reminders,
    charge_back,
    checklists,
    ci_linked_port,
    ci_links,
    clarifications,
    delegation_notifications,
    drafts,
    field_catalogue,
    inbound_mail,
    notifications,
    parts,
    person_data,
    person_mentions,
    portal,
    problem_notifications,
    record_facts,
    release_closing,
    release_duties,
    reminder_notifications,
    reminders,
    repeat_rules,
    report_names,
    request_approval_reminders,
    request_notifications,
    resolution,
    rule_step_notifications,
    sealing_job,
    search_rebuild,
    staff_reply_notifications,
    task_notifications,
    task_reminders,
    vendor_links,
    view_audit,
    workflow_waits,
)
from app.modules.work_items.service.access import permissions
from app.modules.work_items.service.approvals import APPROVER_LEFT, inactive_approvers_schedule
from app.modules.work_items.service.approvals import WHEN_READ_ONLY as INACTIVE_APPROVERS_READ_ONLY
from app.modules.work_items.service.asset_link_port import PORT as ASSET_LINK_PORT
from app.modules.work_items.service.automated import register_triggers
from app.modules.work_items.service.automation import register_types
from app.modules.work_items.service.bulk import WHEN_READ_ONLY as BULK_JOBS_READ_ONLY
from app.modules.work_items.service.catalogue import seed_tenant_defaults as _seed_defaults
from app.modules.work_items.service.change_guard import register as register_change_guard
from app.modules.work_items.service.change_reminders import (
    WHEN_READ_ONLY as CHANGE_REMINDERS_READ_ONLY,
)
from app.modules.work_items.service.closing import (
    register_open_work,
    register_requester_channel,
    resolution_notified,
    unregister_open_work,
    unregister_requester_channel,
)
from app.modules.work_items.service.conversations import RequesterReply, add_requester_reply
from app.modules.work_items.service.custom_values import HIDDEN_LINE as SEALED_HIDDEN_LINE
from app.modules.work_items.service.custom_values import open_sealed_changes
from app.modules.work_items.service.drafts import WHEN_READ_ONLY as DRAFTS_PURGE_READ_ONLY
from app.modules.work_items.service.external_problems import (
    clear_problem_kind_labels,
    create_from_external_problem,
    external_problem_recovered,
    register_problem_kind_labels,
    update_from_external_problem,
)
from app.modules.work_items.service.file_access import FILE_ACCESS
from app.modules.work_items.service.incident_counts import (
    CountsRefused,
    IncidentCount,
    incident_counts,
    incident_counts_by_group,
)
from app.modules.work_items.service.kept_informed import KEPT_INFORMED
from app.modules.work_items.service.person_records import records_requested_by
from app.modules.work_items.service.realtime import CHANNELS, ROUTES
from app.modules.work_items.service.reminders import WHEN_READ_ONLY as PERSONAL_REMINDERS_READ_ONLY
from app.modules.work_items.service.repeat_rules import WHEN_READ_ONLY as REPEAT_INCIDENTS_READ_ONLY
from app.modules.work_items.service.reporting import register_sources, unregister_sources
from app.modules.work_items.service.request_approval_reminders import (
    WHEN_READ_ONLY as REQUEST_APPROVAL_REMINDERS_READ_ONLY,
)
from app.modules.work_items.service.resolution import WHEN_READ_ONLY as AUTO_CLOSE_READ_ONLY
from app.modules.work_items.service.sealing_job import WHEN_READ_ONLY as CUSTOM_FIELD_SEAL_READ_ONLY
from app.modules.work_items.service.search_rebuild import (
    WHEN_READ_ONLY as SEARCH_TEXT_REBUILD_READ_ONLY,
)
from app.modules.work_items.service.sla import register_sla
from app.modules.work_items.service.stage_approvals import register as register_stage_approvals
from app.modules.work_items.service.survey_sending import SURVEY_SENDING
from app.modules.work_items.service.surveys import PERMISSIONS as SURVEY_PERMISSIONS
from app.modules.work_items.service.task_reminders import WHEN_READ_ONLY as TASK_REMINDERS_READ_ONLY
from app.modules.work_items.service.usage import register_record_usage
from app.modules.work_items.service.view_audit import WHEN_READ_ONLY as VIEW_AUDIT_READ_ONLY
from app.modules.work_items.service.visible_incidents import TooManyIds, visible_incidents
from app.modules.work_items.service.work_items import labels_of
from app.modules.work_items.service.worklog_minutes import MinutesRefused, worklog_minutes
from app.shared import tenant_defaults
from app.shared.files.ports import register_owner_access, unregister_owner_access
from app.shared.schedules import ScheduleSpec


def _register_parts() -> None:
    """Open tasks are the record's open work (WP-020f port).

    Workers close records too (bulk), so this runs at import as well as at app startup (after a
    test unregistered it).
    """
    register_open_work(OpenWorkKind.TASKS, parts.open_tasks, parts.complete_tasks)
    # A release's open changes and sub-releases (WP-058b S4): listed, never closed for the user
    # by the "complete open work" setting (each closes through its own rules).
    register_open_work(OpenWorkKind.LINKED_CHANGES, release_closing.open_linked_changes, None)
    register_open_work(OpenWorkKind.CHILD_RELEASES, release_closing.open_sub_releases, None)
    # WP-046a S2 (REQ-INC-077): unticked checklist items are open work too.
    register_open_work(OpenWorkKind.CHECKLISTS, checklists.open_work, checklists.complete_work)


_register_parts()


async def _requested_records(
    session: AsyncSession, person_id: uuid.UUID, cursor: str | None
) -> tuple[list[tuple[str, uuid.UUID]], str | None]:
    return await records_requested_by(session, person_id, cursor=cursor)


# At import too, not only at start: the erasure job runs in the consumers worker, which may never
# run the API's startup hooks (lane A, #502).
register_requested_records(_requested_records)


def _register_ai() -> None:
    """What AI may read of an incident (WP-038): the record page's own rules, through here."""
    register_record_access(INCIDENT.code, ai_sources.may_view_incident)
    register_visible_ids(INCIDENT.code, ai_sources.visible_incident_ids)  # WP-059a S3a
    register_conversation_source(INCIDENT.code, ai_sources.conversation_for)
    register_embedding_source(INCIDENT.code, ai_sources.incident_texts, ai_sources.incident_ids)
    # GDPR erasure (ADR-052, lane C's ai port): the records whose vectors go with the requester.
    register_requested_records(_requested_records)


async def _startup(app: FastAPI) -> None:
    del app
    _register_parts()
    register_owner_access(FILE_ACCESS)
    field_catalogue.register()
    search_rebuild.register()
    sealing_job.register()
    person_data.register()
    person_mentions.register()
    register_sources()  # again after a shutdown (tests start and stop the app)
    _register_ai()


async def _shutdown(app: FastAPI) -> None:
    del app
    unregister_owner_access(FILE_ACCESS.owner_types)
    unregister_sources()
    unregister_record_access(INCIDENT.code)
    unregister_visible_ids(INCIDENT.code)
    unregister_conversation_source(INCIDENT.code)
    unregister_embedding_source(INCIDENT.code)
    # The requested-records lister stays: it is registered at import, and a process that stops an
    # app may still run the erasure job (lane B, #502).


register_record_usage()
# The asset page's linked records (REQ-AST-044, lane B's WP-049b s4a; lane A agreed, rule 8):
# assets ask through their port, answered by this module's visible-only queries.
register_linked_records(ASSET_LINK_PORT)
# WP-053 S5: a CMDB merge moves the records' CI links (cmdb/service/links.py contract).
register_ci_links(ci_links.repoint_ci_links)
# WP-053 S5 (REQ-CMDB-009, -019): open and total linked records per CI, each type's own view.
register_open_counts(ci_links.COUNTS_PORT)
# A CI's Associations tab (WP-053 S5c, lane B's #635 port): its linked work items, visible only.
register_ci_linked_records(ci_linked_port.PORT)
# BID-035: a vendor still linked to a live ticket can't be deleted (procurement asks).
register_vendor_usage(vendor_links.vendor_link_count)
_register_ai()  # at import too: the consumers worker runs the re-embed sweep without startup
register_types()
register_triggers()
register_stage_approvals(tuple(TYPES.values()))  # WP-058a s5: releases' stage approval guard
register_change_guard(tuple(TYPES.values()))  # WP-045a D4: approvals and the outcome
# Release roles as open duties in the role editor's preview (REQ-REL-024 AC2, lane B's #223).
release_duties.register()
register_sla()
# At import, not only at app startup: the consumers worker imports modules without running
# their startup hooks, and report exports run there (lane C, WP-035 session 3).
register_sources()

# Names for report files (WP-035): at import, so the consumers worker has them too.
report_names.register()
# Incident notifications (WP-023, lane B with lane A's review): at import, for the worker too.
notifications.register()
request_notifications.register()
problem_notifications.register()  # WP-044c D15
rule_step_notifications.register()  # D-154 rules: every type's rule-step notice
staff_reply_notifications.register()  # change and release replies settle (lane B's #359)
change_notifications.register()  # WP-045d S3: replaces the change reply-only source
view_audit.register()  # D-176: an owner hears their shared view was made private
task_notifications.register()  # WP-046a S1: a task's owner hears of it (REQ-INC-076)
reminder_notifications.register()  # WP-046a S2: personal reminders alert their owner
delegation_notifications.register()  # WP-047a S3b: both people hear of a delegation
# What other modules may ask about incidents (D-121, knowledge links): at import, as above.
record_facts.register()
# Which kind of work item a save was, for the audit log (WP-064, ADR-045): at import, as above.
audit_subtype.register()
# Incidents from mail (WP-024, lane B with lane A's review): at import, for the worker too.
inbound_mail.register()
# WP-047a S4 (REQ-SR-038): replies to approval mail decide, as above.
approval_mail.register()
# D-157 (lane B; lane A reviews): the requesters of a technician's tickets that link an asset, for
# the assets module's narrower technician write. At import, as above.
register_ticket_requesters(asset_links.linked_requester_ids_select)
# Who may reach work item files: at import too, since mail attachments upload in the worker.
register_owner_access(FILE_ACCESS)
# Fields an admin may restrict per role (ADR-047, identity_access's port): at import, as above.
field_catalogue.register()
search_rebuild.register()  # ADR-047 §6: the search mark commits with the rule
# Work items' slice of a person's erasure (ADR-052): at import, as above.
person_data.register()
person_mentions.register()

# PRT-032: its tenant defaults are seeded at a preview's start (app/shared/tenant_defaults.py).
tenant_defaults.register("work_items", _seed_defaults)
# WP-065 B7 (D-231): a cost centre a request was charged to can't be removed.
register_cost_centre_usage(charge_back.cost_centre_count_of)

module = ModuleSpec(
    name="work_items",
    routers=[
        *(build_router(wtype) for wtype in TYPES.values()),
        # ADM-024 (B): why a person may or may not open a record (roles.manage only)
        *(build_access_router(wtype) for wtype in TYPES.values()),
        portal_router,
        draft_router,  # REQ-INC-019: kept drafts of unsent create forms
        notify_links_router,  # WP-046a S6: stop mails to an address kept informed
        portal_request_router,  # WP-030 D9
        survey_portal_router,  # survey engine SV2: pending surveys (PRT-012)
        survey_link_router,  # SV2: the one-click mail link (D-191), no sign-in
        portal_task_router,  # WP-047a S5: task-only owners' own tasks
        portal_home_router,  # WP-032 D1
        approval_settings_router,  # D-146: the approval chair (WP-048b S2)
        subject_approval_router,  # ADR-060: approvals of other records, and any approval by ID
        survey_router,  # the survey engine SV1: definitions for lane C's designer
        delegation_router,  # WP-047a S3b (REQ-SR-035): approval delegations
        change_board_router,  # WP-045b S2
        repeat_router,  # WP-044c D16: the problem module's
        change_window_router,  # WP-045c: freeze and maintenance windows (ADR-042)
        change_window_change_router,  # WP-045c: a change's conflicts and freeze override
        change_child_router,  # WP-045d S1: child changes and releases
        change_calendar_router,  # WP-045c S3: the change calendar
        release_calendar_router,  # WP-058b S1: the release calendar (same query)
        release_window_router,  # WP-058b S2: a release's freeze override
        portal_change_router,  # WP-045d S4a: requesters' changes in the portal
        my_tasks_router,  # WP-046a S1: your tasks on every type (REQ-INC-076)
        my_reminders_router,  # WP-046a S2: your personal reminders (REQ-INC-082)
        my_timers_router,  # WP-046a S3: your running timers (REQ-INC-069)
    ],
    router_features=[
        *(wtype.feature for wtype in TYPES.values()),
        *(wtype.feature for wtype in TYPES.values()),  # ADM-024 (B), per type
        INCIDENT.feature,  # the portal
        INCIDENT.feature,  # kept drafts (incident-new)
        INCIDENT.feature,  # stopping mails to people kept informed (WP-046a S6)
        SERVICE_REQUEST.feature,
        None,  # pending surveys (SV2): incidents and requests both send them; the invite decides
        None,  # the survey link (SV2): no session, the token is the credential
        SERVICE_REQUEST.feature,  # task-only owners' own plan tasks (WP-047a S5)
        INCIDENT.feature,  # the portal home's summary: the portal is the incident feature's
        None,  # approval settings: the engine is core, every type with approvals uses them
        None,  # ADR-060: other records' approvals; each kind's module is licensed on its own
        None,  # surveys: incidents and requests are both Essentials; rights decide
        SERVICE_REQUEST.feature,  # approval delegations (WP-047a S3b): request approvals
        CHANGE.feature,  # change advisory boards
        PROBLEM.feature,  # repeat incident rules (D-140 item 5: not in Essentials)
        CHANGE.feature,  # change windows
        CHANGE.feature,  # a change's conflicts and freeze override
        CHANGE.feature,  # child changes and releases
        CHANGE.feature,  # the change calendar
        RELEASE.feature,  # the release calendar
        RELEASE.feature,  # a release's freeze override
        CHANGE.feature,  # requesters' changes in the portal
        None,  # your tasks: each type's own licence is checked per type in the service
        None,  # your reminders: each record's own view rule decides what shows
        None,  # your timers: each record's own view rule decides what shows
    ],
    events=EVENTS,
    permissions=(
        *(spec for wtype in PERMISSION_TYPES for spec in permissions(wtype)),
        # Configure the service desk (WP-042, REQ-ADM-019): levels, categories, templates, reply
        # templates and custom fields; settings.manage still grants every area.
        PermissionSpec(
            "config.service_desk", "incident", defaults=((SERVICE_DESK_MANAGER, "all"),)
        ),
        *portal.PERMISSIONS,  # WP-028 D2 (pending the product owner)
        *SURVEY_PERMISSIONS,  # the survey engine: surveys.manage, surveys.view_results
    ),
    channels=CHANNELS,
    realtime=ROUTES,
    # REQ-SR-023 AC2: a deactivated approver's pending approvals go to the fallback.
    consumers=[
        APPROVER_LEFT,
        clarifications.ANSWERS,  # WP-047a S3a (REQ-SR-037 AC2): an answer ends the question
        KEPT_INFORMED,
        SURVEY_SENDING,  # survey engine SV2: an invite when a record closes
        drafts.OWNER_LEFT,
        search_rebuild.FIELD_ACCESS_CHANGED,  # ADR-047 §6: search text rebuilt, closed meanwhile
        view_audit.VIEW_AUDIT,  # D-176: shared views naming a restricted field go private
        workflow_waits.WORKFLOW_WAITS,  # WP-047a S5 follow-up (REQ-SR-053 AC1)
    ],
    on_startup=[_startup],
    on_shutdown=[_shutdown],
    # REQ-INC-096: resolved records the requester was told about close after N business days.
    schedules=[
        # REQ-INC-019: kept drafts untouched for 30 days go (lane B).
        ScheduleSpec(
            "work_items__drafts_purge",
            86400,
            drafts.purge_schedule,
            when_read_only=DRAFTS_PURGE_READ_ONLY,
        ),
        # D-176: shared views whose filter names a restricted or sealed field go private.
        ScheduleSpec(
            "work_items__view_audit",
            view_audit.AUDIT_EVERY_SECONDS,
            view_audit.audit_schedule,
            when_read_only=VIEW_AUDIT_READ_ONLY,
        ),
        # ADR-047 §6: types marked by a custom field's rule change get their search text rebuilt.
        ScheduleSpec(
            "work_items__search_text_rebuild",
            60,
            search_rebuild.rebuild_schedule,
            when_read_only=SEARCH_TEXT_REBUILD_READ_ONLY,
        ),
        # Sensitive custom fields: stored values follow the mark (WP-057 S3b-2b).
        ScheduleSpec(
            "work_items__custom_field_seal",
            30,
            sealing_job.seal_schedule,
            when_read_only=CUSTOM_FIELD_SEAL_READ_ONLY,
        ),
        ScheduleSpec(
            "work_items__auto_close",
            900,
            resolution.auto_close_schedule,
            when_read_only=AUTO_CLOSE_READ_ONLY,
        ),
        # REQ-SR-023 AC3: daily, no approval waits on someone no longer active.
        ScheduleSpec(
            "work_items__inactive_approvers",
            86400,
            inactive_approvers_schedule,
            when_read_only=INACTIVE_APPROVERS_READ_ONLY,
        ),
        # Bulk jobs (WP-020d): picked up within seconds of being asked for, like people imports.
        ScheduleSpec(
            "work_items__bulk_jobs", 5, bulk.run_bulk_jobs, when_read_only=BULK_JOBS_READ_ONLY
        ),
        # WP-044c D16 (REQ-PRB-068): repeat incident rules, every 15 minutes, without AI.
        ScheduleSpec(
            "work_items__repeat_incidents",
            900,
            repeat_rules.repeat_schedule,
            when_read_only=REPEAT_INCIDENTS_READ_ONLY,
        ),
        # WP-045d S3 (REQ-CHG-091, -105): change reminders, each raised once.
        ScheduleSpec(
            "work_items__change_reminders",
            change_reminders.EVERY_SECONDS,
            change_reminders.reminders_schedule,
            when_read_only=CHANGE_REMINDERS_READ_ONLY,
        ),
        # WP-047a S3a (REQ-SR-034): request approval reminders and escalation, each slot once.
        ScheduleSpec(
            "work_items__request_approval_reminders",
            request_approval_reminders.EVERY_SECONDS,
            request_approval_reminders.reminders_schedule,
            when_read_only=REQUEST_APPROVAL_REMINDERS_READ_ONLY,
        ),
        # WP-046a S1 (REQ-INC-073 AC2, -076): task reminders and overdue tasks, each raised once.
        ScheduleSpec(
            "work_items__task_reminders",
            task_reminders.EVERY_SECONDS,
            task_reminders.reminders_schedule,
            when_read_only=TASK_REMINDERS_READ_ONLY,
        ),
        # WP-046a S2 (REQ-INC-082 AC1): personal reminders, each alert raised once.
        ScheduleSpec(
            "work_items__personal_reminders",
            reminders.EVERY_SECONDS,
            reminders.reminders_schedule,
            when_read_only=PERSONAL_REMINDERS_READ_ONLY,
        ),
    ],
)

# Ports for other modules (WP-020f): open work on a record, and channels that tell requesters.
# ADR-060: approvals for other records, the port procurement and assets call.
from app.modules.work_items.domain.approval_subjects import (  # noqa: E402 - the port, grouped
    ApprovalSubject,
    StageSpec,
    SubjectPolicy,
)

# ADR-060's wiring note (lane B's B2/B3; lane C OK'd, rule 8): procurement can't import work_items
# (work_items → assets → procurement), so the approvals engine registers with procurement here:
# requests, cancels, approvers_of (B3's separation of duties) and kind registration.
from app.modules.work_items.service import procurement_port  # noqa: E402 - after the port
from app.modules.work_items.service.subject_approvals import (  # noqa: E402 - the port, grouped
    ApprovalSummary,
    SubjectOutcome,
    register_subject_kind,
    unregister_subject_kind,
)
from app.modules.work_items.service.subject_approvals import (  # noqa: E402 - B2-UI (lane B)
    RoundRow as ApprovalRoundRow,
)
from app.modules.work_items.service.subject_approvals import (  # noqa: E402 - B2-UI (lane B)
    SubjectRound as ApprovalSubjectRound,
)
from app.modules.work_items.service.subject_approvals import (  # noqa: E402 - B3 (lane B)
    approvers_of as approval_approvers_of,
)
from app.modules.work_items.service.subject_approvals import (  # noqa: E402 - B2-UI (lane B)
    rows_of as approval_rows_of,
)

procurement_port.register()
from app.modules.work_items.service.subject_approvals import cancel as cancel_approval  # noqa: E402
from app.modules.work_items.service.subject_approvals import request as request_approval  # noqa: E402
from app.modules.work_items.service.subject_approvals import state_of as approval_state_of  # noqa: E402

__all__ = [
    "SEALED_HIDDEN_LINE",
    "ApprovalRoundRow",
    "ApprovalSubject",
    "ApprovalSubjectRound",
    "ApprovalSummary",
    # D-229 (WP-065 B8): incidents on linked assets and CIs, for lane B's vendor scorecards.
    "CountsRefused",
    # WP-053 S7a (D-050): incidents from an outside system's problems, for monitoring_integrations.
    "ExternalProblemRefused",
    "ExternalRecordRef",
    "ExternalSource",
    "IncidentCount",
    # WP-065 B6 (lane B, lane C reviews): worklog minutes for contract entitlements.
    "MinutesRefused",
    "OpenItem",
    "OpenWorkKind",
    "RequesterReply",
    "StageSpec",
    "SubjectOutcome",
    "SubjectPolicy",
    "TimesRefused",
    "TooManyIds",
    "add_requester_reply",
    "approval_approvers_of",
    "approval_rows_of",
    "approval_state_of",
    "cancel_approval",
    "clear_problem_kind_labels",
    "create_from_external_problem",
    "external_problem_recovered",
    "incident_counts",
    "incident_counts_by_group",
    # Display IDs and subjects of records another module already checked (lane B's asset history,
    # WP-049b S4a; the workflow overview).
    "labels_of",
    "module",
    "open_sealed_changes",
    "records_requested_by",
    "register_open_work",
    "register_problem_kind_labels",
    "register_requester_channel",
    "register_subject_kind",
    "request_approval",
    "resolution_notified",
    # B8 (lane B's contract service targets): ticket times per contract, registered below.
    "ticket_times_for_contracts",
    "unregister_open_work",
    "unregister_requester_channel",
    "unregister_subject_kind",
    "update_from_external_problem",
    # WP-065 B6: the incidents a person may see among some IDs, named (contract line uses).
    "visible_incidents",
    "worklog_minutes",
]

# B8 contract service targets (lane B's 9014; agreed 29 Dec, rule 8): procurement can't import
# work_items, so the ticket times behind a contract's targets register with it here.
from app.modules.procurement import register_ticket_times  # noqa: E402 - after the port
from app.modules.work_items.service.ticket_times import (  # noqa: E402 - after the port
    TimesRefused,
    ticket_times_for_contracts,
)

register_ticket_times(ticket_times_for_contracts)
