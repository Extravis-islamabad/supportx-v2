"""System module: liveness and readiness of the API process (ADR-018), and platform services.

Health: no tables, no events; one consumer, the dev-only event logger (service/dev_event_log.py).
It is also the reference example of the module registry contract: one `MAIL_SEND = ConsumerSpec(
    name="system__mail_send",
    event_types=(MailQueued.event_type,),
    handler=mail.on_mail_queued,
    ack_wait_seconds=120,  # a slow mail server, a 10 MB attachment
)

module = ModuleSpec(...)`
declaring routers, lifecycle hooks and consumers.

Platform services (architecture.md §6.8) live in `app/shared` and own their tables there; only
modules are registered, so this module mounts them: files (WP-022, ADR-028, `api/files.py`,
`service/files.py`): routes, the scan consumer, schedules, events, realtime, the `files.manage`
permission, the `storage_gb` usage counter and the quota source; action links (WP-030 s3,
`api/action_links.py`): the peek and use routes; the shared list-settings store (WP-049b s4a,
`api/list_settings.py`): per-person columns, saved views and favourites of registered lists;
release flags (ADR-058, `api/release_flags.py`): which unfinished work is shown yet.
"""

from datetime import timedelta

from fastapi import FastAPI

from app.core.authorization import PermissionSpec
from app.core.config import Settings
from app.core.database import Database, database_ssl
from app.core.logging import get_logger
from app.core.modules import ModuleSpec
from app.modules.audit import (
    SystemLogCode,
    SystemLogEntryIn,
    SystemLogSeverity,
    record_system_alone,
)
from app.modules.licensing import licence_refusal
from app.modules.system.api.action_links import public_router as public_links_router
from app.modules.system.api.action_links import router as action_links_router
from app.modules.system.api.files import MANAGE as FILES_MANAGE
from app.modules.system.api.files import router as files_router
from app.modules.system.api.imports import router as imports_router
from app.modules.system.api.list_settings import router as list_settings_router
from app.modules.system.api.release_flags import router as release_flags_router
from app.modules.system.api.routes import router
from app.modules.system.domain.readiness import DependencyProbe
from app.modules.system.infra.probes import (
    DatabaseLocaleProbe,
    KeycloakProbe,
    LicenceProbe,
    MalwareSignaturesProbe,
    NatsProbe,
    PostgresProbe,
    SessionKeysProbe,
    ValkeyProbe,
    WorkerHeartbeatProbe,
)
from app.modules.system.service import files, imports, list_settings, mail
from app.modules.system.service.dev_event_log import DEV_EVENT_LOGGER
from app.modules.system.service.readiness import ReadinessService
from app.shared import release_flags
from app.shared.events import BusNames, ConsumerSpec
from app.shared.files.events import EVENTS as FILE_EVENTS
from app.shared.files.events import FileUploaded
from app.shared.files.ports import register_owner_access, register_quota
from app.shared.files.service.core import FileServices
from app.shared.imports.events import EVENTS as IMPORT_EVENTS
from app.shared.list_settings.events import EVENTS as LIST_SETTINGS_EVENTS
from app.shared.mail.events import EVENTS as MAIL_EVENTS
from app.shared.mail.events import MailQueued
from app.shared.schedules import ScheduleSpec
from app.shared.tenants import Keep, each_tenant

log = get_logger(__name__)

# Read-only licences (ADR-055, D-201): what this module keeps running.
_KEEP_SECURITY = Keep("D-201: security and audit keep running")
_KEEP_HOUSEKEEPING = Keep("D-201: housekeeping keeps running")
_KEEP_QUEUED_MAIL = Keep("D-201: mail already queued is delivered")


def build_readiness_service(settings: Settings) -> ReadinessService:
    """Probe every configured dependency (PostgreSQL, Valkey, NATS critical; Keycloak reported).

    Unconfigured dependencies are reported as such, not skipped (an unconfigured Keycloak is a
    configuration error and keeps the pod unready). A configured Keycloak that does not answer is
    informational (ADR-051): signed-in people never need it per request (sessions live in Valkey,
    the keys are cached), so a Keycloak outage must only stop new sign-ins, never take every API
    pod out of service. The event workers are reported from their heartbeats as informational
    checks too.
    """
    probes: list[DependencyProbe] = []
    not_configured: list[str] = []
    for name, url, probe_type in (
        ("postgres", settings.database_url, PostgresProbe),
        ("valkey", settings.valkey_url, ValkeyProbe),
        ("nats", settings.nats_url, NatsProbe),
    ):
        if url is None:
            not_configured.append(name)
        else:
            found = url.get_secret_value()
            if probe_type is ValkeyProbe:
                probes.append(ValkeyProbe(found, settings))
            elif probe_type is PostgresProbe:
                probes.append(PostgresProbe(found, database_ssl(settings.database_ssl_root_cert)))
            elif probe_type is NatsProbe:
                probes.append(NatsProbe(found, settings.nats_tls_ca_file))
            else:
                probes.append(probe_type(found))
    informational: list[DependencyProbe] = []
    if settings.oidc_issuer is None:
        not_configured.append("keycloak")
    else:
        # The realm as this process reaches it (inside a cluster: the internal URL, WP-014).
        # Informational, not critical (ADR-051): listed under `degraded` when it fails.
        informational.append(KeycloakProbe(settings.oidc_internal_url or settings.oidc_issuer))
    return ReadinessService(
        probes,
        not_configured=not_configured,
        informational=[
            *informational,
            *_database_locale_probes(settings),
            *_worker_probes(settings),
            *_scanner_probes(settings),
            *_session_key_probes(settings),
            # D-212: a refused licence is a /ready warning (state and reason only).
            LicenceProbe(licence_refusal),
        ],
        timeout=settings.readiness_timeout_seconds,
    )


def _database_locale_probes(settings: Settings) -> list[DependencyProbe]:
    """The database's LC_CTYPE (informational), when PostgreSQL is configured."""
    if settings.database_url is None:
        return []
    return [
        DatabaseLocaleProbe(
            settings.database_url.get_secret_value(),
            database_ssl(settings.database_ssl_root_cert),
        )
    ]


# More listed sign-in keys than this is a warning (D-162): newest, one in its overlap, one spare.
SESSION_KEYS_WARN_ABOVE = 3


def _session_key_probes(settings: Settings) -> list[DependencyProbe]:
    """The sign-in key count (informational), when a key ring is configured."""
    listed = len(settings.session_key_entries())
    if not listed:
        return []
    return [SessionKeysProbe(listed, most=SESSION_KEYS_WARN_ABOVE)]


def _scanner_probes(settings: Settings) -> list[DependencyProbe]:
    """ClamAV's signature age (informational), when a scanner is installed (WP-014b)."""
    scanner = FileServices.from_settings(settings).scanner
    if not scanner.available:
        return []
    return [
        MalwareSignaturesProbe(
            scanner, stale_after=timedelta(hours=settings.files_signature_ready_warn_hours)
        )
    ]


def _worker_probes(settings: Settings) -> list[DependencyProbe]:
    """Heartbeats of the event workers (informational): relay, consumers, realtime fan-out."""
    if settings.nats_url is None:
        return []  # already reported as nats: not_configured
    bucket = BusNames(settings.events_namespace).heartbeat_bucket
    return [
        WorkerHeartbeatProbe(
            settings.nats_url.get_secret_value(),
            name=name,
            bucket=bucket,
            kind=kind,
            stale_after_s=settings.heartbeat_stale_seconds,
            backlog_after_s=settings.event_backlog_stalled_seconds if kind == "relay" else None,
            tls_ca_file=settings.nats_tls_ca_file,
        )
        for name, kind in (
            ("outbox_relay", "relay"),
            ("event_consumers", "consumers"),
            ("realtime_fanout", "fanout"),
        )
    ]


async def _startup(app: FastAPI) -> None:
    settings: Settings = app.state.settings
    app.state.readiness = build_readiness_service(settings)
    # A malformed files key ring fails startup here, loudly, rather than at the first upload.
    setattr(app.state, files.FILES_STATE, FileServices.from_settings(settings))
    register_quota(files.storage_limit_bytes)
    # Release flags (ADR-058) from settings; a malformed setting already failed Settings above.
    release_flags.configure(settings)
    refusal = licence_refusal()  # licensing starts before system (modules start by name)
    if refusal is not None and app.state.db is not None:
        await log_licence_refusal(app.state.db, refusal)


# D-212: each start with a refused licence leaves an entry in every tenant's system log.
LICENCE_REFUSED_LOG = "system.licence_refused"
_KEEP_LICENCE_REFUSED = Keep("D-201: security and audit keep running (D-212 licence refusals)")


async def log_licence_refusal(database: Database, refusal: str) -> None:
    """One system log entry per tenant for a licence the licence core refused (D-212).

    The entry is licensing's own code, written here because the audit module imports licensing
    (so licensing cannot import audit). It names the state and the reason code only, never the
    licence's contents or this host's fingerprint, like the admins' banner and /ready.
    """
    entry = SystemLogEntryIn(
        module="licensing",
        code=SystemLogCode.LICENCE_CHECK_FAILED,
        severity=SystemLogSeverity.ERROR,
        params={"reason": refusal, "state": "read_only"},
    )
    try:
        async for tenant_id in each_tenant(
            database, purpose=LICENCE_REFUSED_LOG, when_read_only=_KEEP_LICENCE_REFUSED
        ):
            await record_system_alone(database, tenant_id, entry)
    except Exception as exc:  # noqa: BLE001 - a log line must never stop the start (D-212)
        log.warning("licence_refusal_log_failed", error=type(exc).__name__)


FILE_SCAN = ConsumerSpec(
    name="system__file_scan",
    when_read_only=_KEEP_SECURITY,
    event_types=(FileUploaded.event_type,),
    handler=files.on_file_uploaded,
    # A 100 MB file through clamd can take a while; redeliveries must not overlap a running scan.
    ack_wait_seconds=300,
)

MAIL_SEND = ConsumerSpec(
    name="system__mail_send",
    when_read_only=_KEEP_QUEUED_MAIL,
    event_types=(MailQueued.event_type,),
    handler=mail.on_mail_queued,
    ack_wait_seconds=120,  # a slow mail server, a 10 MB attachment
)

module = ModuleSpec(
    name="system",
    routers=[
        router,
        files_router,
        imports_router,
        action_links_router,
        public_links_router,
        list_settings_router,
        release_flags_router,
    ],
    on_startup=[_startup],
    consumers=[DEV_EVENT_LOGGER, FILE_SCAN, MAIL_SEND],
    events=(*FILE_EVENTS, *MAIL_EVENTS, *LIST_SETTINGS_EVENTS, *IMPORT_EVENTS),
    permissions=[PermissionSpec(FILES_MANAGE)],
    realtime=[*files.REALTIME, *list_settings.REALTIME, *imports.REALTIME],
    channels=imports.CHANNELS,  # ADR-061: an import run's page
    schedules=[
        ScheduleSpec(
            "system__files_scan_sweep", 300, files.scan_sweep, when_read_only=_KEEP_SECURITY
        ),
        ScheduleSpec("system__files_purge", 3600, files.purge, when_read_only=_KEEP_HOUSEKEEPING),
        ScheduleSpec(
            "system__files_scanner_check", 3600, files.check_scanner, when_read_only=_KEEP_SECURITY
        ),
        ScheduleSpec("system__mail_retry", 60, mail.retry, when_read_only=_KEEP_QUEUED_MAIL),
        ScheduleSpec("system__mail_purge", 3600, mail.purge, when_read_only=_KEEP_HOUSEKEEPING),
        # ADR-061: queued upload imports (a read-only tenant's fail, labelled).
        ScheduleSpec(
            "system__imports", 30, imports.run_imports, when_read_only=imports.WHEN_READ_ONLY
        ),
        # ADR-061 B6: files, unreviewed rows and old runs go after their retention.
        ScheduleSpec(
            "system__imports_purge", 3600, imports.purge, when_read_only=imports.PURGE_READ_ONLY
        ),
    ],
    usage_counters={"storage_gb": files.storage_gb_used},
)

# ADR-061 B2: an import's uploaded file opens only for its run's readers (private).
register_owner_access(imports.IMPORT_RUN_FILE_ACCESS)

# ADR-061 B6: erasure reaches imports, as the run's actor and as a subject.
from app.modules.system.service import import_erasure as _import_erasure  # noqa: E402

_import_erasure.register()

__all__ = ["module"]
