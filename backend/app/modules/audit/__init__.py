"""Audit module (WP-018, ADR-027): the tamper-evident audit log (architecture.md §7.4).

Security-relevant actions are written to an append-only log, separate from field history, and
sealed into a per-tenant hash chain with signed anchors. Reading the log is audited too.

Public interface for other modules:

* `audited(action, object_type=..., object_param=...)`: route dependency for privileged writes
  (`note: Annotated[AuditNote, audited(...)]` to add details);
* `audit_read(ReadCategory.X, ...)`: route dependency for sensitive reads;
* `record_alone(database, context, action_code=..., facts=...)`: entries outside a route
  transaction (sign-in); `record(session, action_code=..., facts=WORKER, ...)` inside a worker's
  transaction (the files service's scan and purge jobs);
* `erase_subject(session, user_id)`: personal-data erasure that keeps the chain verifiable;
  `erase_saved_searches(session, user_id)`: their saved audit searches go (ADR-052, the audit
  module's part of a person's erasure);
* `record_system(session, SystemLogEntryIn(...))` / `record_system_alone(database, tenant_id,
  ...)`: the system log (REQ-AUD-016, WP-057 S5b): what a module did on its own or what failed,
  as a code from `SystemLogCode` with small params and the object it's about;
* `entries_for_changes(session, change_ids)`: which field-history saves have an audit entry
  (record history shows the link only to holders of `audit.view`, REQ-AUD-006).
"""

from fastapi import FastAPI

from app.core.authorization import PermissionSpec
from app.core.errors import register_error_observer, unregister_error_observer
from app.core.modules import ModuleSpec
from app.modules.audit.api.routes import (
    EXPORT,
    MANAGE,
    VERIFY,
    VIEW,
    VIEW_PERSONAL_ACCESS,
    router,
)
from app.modules.audit.api.siem import router as siem_router
from app.modules.audit.api.system_log import router as system_log_router
from app.modules.audit.domain.catalogue import (
    AuditActorType,
    AuditCategory,
    AuditOutcome,
    ReadCategory,
)
from app.modules.audit.domain.system_log import (
    SystemLogCode,
    SystemLogEntryIn,
    SystemLogObject,
    SystemLogSeverity,
)
from app.modules.audit.events import EVENTS
from app.modules.audit.service.access_log import Accessor as AccessAccessor
from app.modules.audit.service.access_log import record_access
from app.modules.audit.service.erasure import erase_saved_searches, erase_subject
from app.modules.audit.service.jobs import (
    SIEM_EVERY_SECONDS,
    anchor_all,
    ensure_partitions,
    expire_all_exports,
    expire_all_restored,
    on_entry_recorded,
    on_export_requested,
    on_restore_requested,
    on_verification_requested,
    run_retention,
    seal_sweep,
    siem_delivery,
    verify_due,
)
from app.modules.audit.service.queries import (
    ACTOR_FIELDS,
    ActorEntry,
    actor_entries,
    entries_for_changes,
)
from app.modules.audit.service.read_only_skips import record_skipped
from app.modules.audit.service.realtime import CHANNELS, ROUTES
from app.modules.audit.service.recording import (
    WORKER,
    AuditNote,
    LifecycleSink,
    RequestFacts,
    audit_read,
    audited,
    log_refusal,
    record,
    record_alone,
)
from app.modules.audit.service.redaction import redact_signed_history
from app.modules.audit.service.siem import SignInRow, register_sign_in_source
from app.modules.audit.service.siem import plaintext_destinations as plaintext_siem_destinations
from app.modules.audit.service.system_log import (
    record_system,
    record_system_alone,
    record_system_coalesced,
)
from app.shared.events import ConsumerSpec
from app.shared.history import register_audit_sink
from app.shared.schedules import ScheduleSpec
from app.shared.tenants import Keep, register_skip_recorder

# Read-only licences (ADR-055, D-201): what this module keeps running.
_KEEP_SECURITY = Keep("D-201: security and audit keep running")

AUDITOR = "auditor"
MANAGE_HOLDS = "audit.manage_holds"

# Every save of a lifecycle record type gets its audit entry (WP-064). Set on import, like the
# identity module's people names, so the API and every worker that loads the modules have it.
register_audit_sink(LifecycleSink())
# Events skipped while a licence is read-only reach the system log (ADR-055 §7), set on import too.
register_skip_recorder(record_skipped)

# Separation of duties (D-076): auditors read, search, export and verify, and change nothing;
# settings stay with tenant administrators. Nobody can change or delete an entry.
PERMISSIONS = (
    PermissionSpec(VIEW, defaults=((AUDITOR, "all"),)),
    PermissionSpec(EXPORT, defaults=((AUDITOR, "all"),)),
    PermissionSpec(VERIFY, defaults=((AUDITOR, "all"),)),
    PermissionSpec(MANAGE),
    # REQ-AUD-017 (WP-057 S3b-1): tenant administrators by default; a DPO role may hold only it.
    PermissionSpec(VIEW_PERSONAL_ACCESS),
    # Legal hold on a person (H1, D-171): setting and lifting it, each audited with the reason.
    # Tenant admins only (no defaults): a hold stops a GDPR erasure.
    PermissionSpec(MANAGE_HOLDS),
)


async def _startup(app: FastAPI) -> None:
    del app
    register_error_observer(log_refusal)


async def _shutdown(app: FastAPI) -> None:
    del app
    unregister_error_observer(log_refusal)


module = ModuleSpec(
    name="audit",
    routers=[router, system_log_router, siem_router],
    on_startup=[_startup],
    on_shutdown=[_shutdown],
    events=EVENTS,
    permissions=PERMISSIONS,
    channels=CHANNELS,
    realtime=ROUTES,
    consumers=[
        ConsumerSpec(
            name="audit__seal",
            when_read_only=_KEEP_SECURITY,
            event_types=("audit.entry.recorded",),
            handler=on_entry_recorded,
        ),
        ConsumerSpec(
            name="audit__export",
            when_read_only=Keep("D-201: people may export their data (architecture.md §13)"),
            event_types=("audit.export.requested",),
            handler=on_export_requested,
            ack_wait_seconds=900,
        ),
        ConsumerSpec(
            name="audit__verify_on_demand",
            when_read_only=_KEEP_SECURITY,
            event_types=("audit.verification.requested",),
            handler=on_verification_requested,
            ack_wait_seconds=900,
        ),
        ConsumerSpec(
            name="audit__restore",
            when_read_only=_KEEP_SECURITY,
            event_types=("audit.archive.restore_requested",),
            handler=on_restore_requested,
            ack_wait_seconds=900,
        ),
    ],
    schedules=[
        ScheduleSpec("audit__seal_sweep", 60, seal_sweep, when_read_only=_KEEP_SECURITY),
        ScheduleSpec("audit__anchor", 300, anchor_all, when_read_only=_KEEP_SECURITY),
        ScheduleSpec("audit__verify", 900, verify_due, when_read_only=_KEEP_SECURITY),
        ScheduleSpec("audit__partitions", 86400, ensure_partitions, when_read_only=_KEEP_SECURITY),
        ScheduleSpec(
            "audit__exports_expire", 3600, expire_all_exports, when_read_only=_KEEP_SECURITY
        ),
        ScheduleSpec("audit__retention", 86400, run_retention, when_read_only=_KEEP_SECURITY),
        ScheduleSpec(
            "audit__restored_expire", 3600, expire_all_restored, when_read_only=_KEEP_SECURITY
        ),
        ScheduleSpec(
            "audit__siem_delivery", SIEM_EVERY_SECONDS, siem_delivery, when_read_only=_KEEP_SECURITY
        ),
    ],
)

# ADR-054: the platform audit chain's one way in, for platform writers (the sign-in address job).
from app.modules.audit.domain.platform import (  # noqa: E402 - beside its __all__ entry
    SIGN_IN_ADDRESSES_RUN,
    SIGN_IN_CLIENT_DRIFT,
)
from app.modules.audit.service.platform_chain import append as append_platform  # noqa: E402

__all__ = [
    "ACTOR_FIELDS",
    "AUDITOR",
    "MANAGE_HOLDS",
    "SIGN_IN_ADDRESSES_RUN",
    "SIGN_IN_CLIENT_DRIFT",
    "WORKER",
    "AccessAccessor",
    "ActorEntry",
    "AuditActorType",
    "AuditCategory",
    "AuditNote",
    "AuditOutcome",
    "ReadCategory",
    "RequestFacts",
    "SignInRow",
    "SystemLogCode",
    "SystemLogEntryIn",
    "SystemLogObject",
    "SystemLogSeverity",
    "actor_entries",
    "append_platform",
    "audit_read",
    "audited",
    "entries_for_changes",
    "erase_saved_searches",
    "erase_subject",
    "module",
    "plaintext_siem_destinations",
    "record",
    "record_access",
    "record_alone",
    "record_system",
    "record_system_alone",
    "record_system_coalesced",
    "redact_signed_history",
    "register_sign_in_source",
]
