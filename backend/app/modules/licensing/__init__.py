"""Licensing module: the entitlement interface (architecture.md §13; WP-009; CLAUDE.md rule f).

The ONLY place that knows where licence data comes from. Everything else asks through:

    has_feature(tenant_id, feature)          require_feature(tenant_id, feature)
    check_limit(session, limit, adding)      remaining(session, limit)
    reserve_capacity(session, limit, ...)    current_state(tenant_id)      summary(session)
    may_write(tenant_id)                     writable_state(tenant_id)     require_writable(...)

and modules declare their feature in their ModuleSpec (`feature="change"`), which gates all
their routes automatically (app/core/entitlements.py). See docs/architecture/entitlements.md.

The provider is configuration (SUPPORTX_ENTITLEMENT_PROVIDER), resolved here and nowhere else.
"""

import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, time
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from app.build_info import is_dev_build, licence_file_required, release_date
from app.core.authorization import AUTHORIZER_STATE, Authorizer, PermissionSpec
from app.core.entitlements import ENTITLEMENT_GATE_STATE
from app.core.errors import ServiceUnavailable
from app.core.logging import get_logger
from app.core.modules import ModuleRegistry, ModuleSpec, UsageCounter
from app.core.tenancy import TenantContext
from app.core.valkey import client as valkey_client
from app.modules.licensing.api.routes import router
from app.modules.licensing.domain.activation import ActivationError
from app.modules.licensing.domain.catalogue import Edition, Feature, LimitKey, unknown_features
from app.modules.licensing.domain.entitlement import (
    Entitlement,
    EntitlementState,
    LimitCheck,
    StateReason,
    Status,
    Term,
)
from app.modules.licensing.domain.licence import LicenceRejectedError
from app.modules.licensing.events import EVENTS
from app.modules.licensing.infra.cache import EntitlementCache, NoCache, ValkeyEntitlementCache
from app.modules.licensing.infra.onprem import LicenceCoreVerifier, load_core
from app.modules.licensing.infra.providers import (
    LicenceFileProvider,
    NoInstallationCheck,
    StaticProvider,
    SubscriptionProvider,
)
from app.modules.licensing.infra.stored_binding import StoredBinding
from app.modules.licensing.service.activation import COMMANDS as ACTIVATION_COMMANDS
from app.modules.licensing.service.activation import run_in_cluster as run_activation
from app.modules.licensing.service.cache_consumer import CACHE_INVALIDATION
from app.modules.licensing.service.entitlements import (
    EntitlementService,
    Summary,
    install,
    installed,
    uninstall,
)
from app.modules.licensing.service.gate import EntitlementRateLimits, RouteGate
from app.modules.licensing.service.licence_check import EVERY_SECONDS as LICENCE_CHECK_EVERY_SECONDS
from app.modules.licensing.service.licence_check import ImportRefusedError as LicenceImportRefused
from app.modules.licensing.service.licence_check import import_in_cluster as import_licence
from app.modules.licensing.service.licence_check import run_in_cluster as run_licence_check
from app.modules.licensing.service.ports import EntitlementProvider
from app.modules.licensing.service.realtime import ROUTES as REALTIME_ROUTES
from app.modules.licensing.service.subscriptions import (
    SubscriptionPlan,
    apply_subscription,
    current_subscription,
)
from app.modules.licensing.service.warnings import SCHEDULE as WARNINGS_SCHEDULE
from app.modules.licensing.service.warnings import WHEN_READ_ONLY as WARNINGS_WHEN_READ_ONLY
from app.modules.licensing.service.warnings import warning_sweep
from app.shared.api.ratelimit import RATE_LIMITER_STATE, RateLimiter
from app.shared.schedules import ScheduleSpec
from app.shared.tenants import WriteState, register_write_state

if TYPE_CHECKING:
    import valkey.asyncio

    from app.core.config import Settings
    from app.core.database import Database

log = get_logger(__name__)

# Where the chart mounts the licence Secret (templates/api.yaml); an on-prem build reads it there
# when SUPPORTX_LICENCE_FILE is not set.
DEFAULT_LICENCE_FILE = Path("/etc/supportx/licence/licence.json")


class ModuleFeatureError(RuntimeError):
    """A module declares a feature or usage counter the catalogue does not know."""


def build_provider(settings: "Settings", database: "Database | None") -> EntitlementProvider | None:
    """The configured provider; None when it cannot run here (no database for subscriptions).

    A licence file the licence core refuses never stops startup (D-212): the provider reports
    the refusal and every tenant is read-only.
    """
    required = licence_file_required()
    if required and settings.entitlement_provider != "licence_file":
        # WP-014c's release blocker (ADR-057): an on-prem build reads its signed licence file,
        # whatever an operator configures; a subscription provider here would let them write
        # their own plan rows. Logged, never refused: refusing would stop the start (D-212).
        log.warning(
            "entitlement_provider_ignored",
            configured=settings.entitlement_provider,
            used="licence_file",
        )
    if required or settings.entitlement_provider == "licence_file":
        path = settings.licence_file or (DEFAULT_LICENCE_FILE if required else None)
        if path is None:  # pragma: no cover - rejected by Settings validation
            raise LicenceRejectedError(
                reason="licence_unreadable", detail="SUPPORTX_LICENCE_FILE is not set"
            )
        return LicenceFileProvider(
            path,
            verifier=LicenceCoreVerifier(
                load_core(),
                # Only a dev BUILD, never a profile alone: the profile is an operator's chart
                # value, the build is not (lane C's #833 review; ADR-057's input table).
                allow_unsigned=is_dev_build() and settings.profile in {"dev", "test"},
                allow_dev_core=is_dev_build() and settings.licence_allow_dev_core,
                dev_public_key=settings.licence_dev_public_key,
            ),
            # The binding is the licence worker's (WP-013 S2b-3): it decides, stores it, and
            # every API process applies the stored decision (`binding` below).
            installation=NoInstallationCheck(),
            # §13.5 at run time: a release dated after maintenance_until is read-only. The date
            # is the image's build constant, never a setting an operator could override.
            release_date=_release_day(),
            # The stored licence (it wins over the file) and the worker's decision, read at most
            # every 30 s; without a database (a bare tool) the file alone, as before.
            binding=StoredBinding(database) if database is not None else None,
        )
    return None if database is None else SubscriptionProvider(database)


def _release_day() -> datetime | None:
    """The start (UTC) of this build's release date, or None in a dev build."""
    day = release_date()
    return None if day is None else datetime.combine(day, time.min, tzinfo=UTC)


def validate_registry(registry: ModuleRegistry) -> dict[LimitKey, UsageCounter]:
    """Check every module's feature and counters against the catalogue; collect the counters."""
    counters: dict[LimitKey, UsageCounter] = {}
    for spec in registry.modules:
        declared = {f for f in (spec.feature, *spec.router_features) if f is not None}
        if declared and unknown_features(declared):
            msg = f"module {spec.name!r} declares unknown features {sorted(declared)!r}"
            raise ModuleFeatureError(msg)
        for key, counter in spec.usage_counters.items():
            if key not in {limit.value for limit in LimitKey}:
                msg = f"module {spec.name!r} counts unknown limit {key!r}"
                raise ModuleFeatureError(msg)
            if LimitKey(key) in counters:
                msg = f"limit {key!r} is counted by more than one module"
                raise ModuleFeatureError(msg)
            counters[LimitKey(key)] = counter
    return counters


@dataclass(frozen=True)
class _Built:
    service: EntitlementService
    client: "valkey.asyncio.Valkey | None"


def _build_service(
    settings: "Settings", database: "Database | None", registry: ModuleRegistry
) -> _Built | None:
    """Provider, cache and counters, as the API and every worker use them (None: no provider)."""
    counters = validate_registry(registry)
    try:
        provider = build_provider(settings, database)
    except LicenceRejectedError as exc:
        log.error("licence_rejected", reason=exc.reason)  # noqa: TRY400 - reason only, no trace
        raise
    if provider is None:
        log.warning("entitlements_unavailable", reason="no_database")
        return None
    if isinstance(provider, LicenceFileProvider) and release_date() is None:
        # Release images carry their date (WP-014c); without it maintenance_until is not held.
        log.warning("licence_release_date_unknown")
    cache: EntitlementCache = NoCache()
    client = None
    if settings.valkey_url is not None and settings.entitlement_cache_ttl_seconds > 0:
        client = valkey_client(settings)
        cache = ValkeyEntitlementCache(
            client,
            prefix=settings.valkey_key_prefix,
            ttl_seconds=settings.entitlement_cache_ttl_seconds,
        )
    return _Built(EntitlementService(provider, cache=cache, counters=counters), client)


async def _prime(service: EntitlementService) -> None:
    """The stored licence applied first, then the refusal (if any) logged once.

    Before anything reads `refusal`: the system module's start (it starts after licensing and
    writes a system log entry per tenant for a refusal) and /ready.
    """
    provider = service.provider
    if not isinstance(provider, LicenceFileProvider):
        return
    await provider.prime()
    if provider.refusal is not None:
        # D-212: read-only, never a refusal to start. The reason code only, never the licence.
        log.error("licence_refused", reason=provider.refusal, state="read_only")


async def _startup(app: FastAPI) -> None:
    app.state.entitlements = None
    setattr(app.state, ENTITLEMENT_GATE_STATE, None)
    built = _build_service(app.state.settings, app.state.db, app.state.modules)
    if built is None:
        return
    await _prime(built.service)
    start_service(app, built.service)
    app.state.entitlement_clients = built.client


def licence_refusal() -> str | None:
    """Why the licence core refused this installation's licence (D-212), or None.

    A stable code for /ready and the logs (`licence_core_missing`, `signature_invalid`, ...);
    never the licence's contents.
    """
    service = installed()
    provider = None if service is None else service.provider
    return provider.refusal if isinstance(provider, LicenceFileProvider) else None


async def start_worker_service(
    settings: "Settings", database: "Database | None", modules: Sequence[ModuleSpec]
) -> Callable[[], Awaitable[None]]:
    """Install the entitlement service in a worker process; returns its shutdown.

    Worker code asks the same interface as the API (identity_access.subject_for compiles a
    subject with the plan's features; services check limits), so a worker needs the service
    installed too. The API's route gate and rate-limit budgets have no place here.
    """
    built = _build_service(settings, database, ModuleRegistry.from_specs(modules))
    if built is None:
        return _nothing_to_stop
    await _prime(built.service)
    install(built.service)

    async def stop() -> None:
        uninstall(built.service)
        if built.client is not None:
            await built.client.aclose()

    return stop


async def _nothing_to_stop() -> None:
    return None


def start_service(app: FastAPI, service: EntitlementService) -> None:
    """Install `service` for this app: route gate, rate-limit budgets, module functions.

    Tests call this after startup to swap in a StaticProvider-backed service.
    """

    async def is_admin(context: TenantContext) -> bool:
        authorizer: Authorizer | None = getattr(app.state, AUTHORIZER_STATE, None)
        return authorizer is not None and await authorizer.allows(context, "licence.manage")

    app.state.entitlements = service
    setattr(app.state, ENTITLEMENT_GATE_STATE, RouteGate(service, is_admin))
    limiter: RateLimiter | None = getattr(app.state, RATE_LIMITER_STATE, None)
    if limiter is not None:
        base = limiter.provider
        if isinstance(base, EntitlementRateLimits):
            base = base.base
        limiter.provider = EntitlementRateLimits(base, service)
    install(service)


async def _shutdown(app: FastAPI) -> None:
    service = getattr(app.state, "entitlements", None)
    if service is not None:
        uninstall(service)
    client = getattr(app.state, "entitlement_clients", None)
    if client is not None:
        await client.aclose()


# --- public interface for other modules ----------------------------------------------------------


def _service() -> EntitlementService:
    service = installed()
    if service is None:
        raise ServiceUnavailable(code="entitlements_unavailable")
    return service


async def has_feature(tenant_id: uuid.UUID, feature: Feature | str) -> bool:
    """Whether the tenant's plan includes `feature`."""
    return await _service().has_feature(tenant_id, feature)


async def require_feature(tenant_id: uuid.UUID, feature: Feature | str) -> None:
    """403 `entitlement_required` unless the plan includes `feature`."""
    await _service().require_feature(tenant_id, feature)


async def current_state(tenant_id: uuid.UUID) -> Status:
    """Licence state (active / grace / read_only / invalid) right now."""
    return await _service().current_state(tenant_id)


async def writable_state(tenant_id: uuid.UUID, session: AsyncSession | None = None) -> Status:
    """Licence state now, for deciding whether to write (ADR-055); `allows_writes` says it."""
    return await _service().writable_state(tenant_id, session)


async def may_write(tenant_id: uuid.UUID, session: AsyncSession | None = None) -> bool:
    """Whether the tenant may change data now: active or grace (architecture.md §13.6).

    The one check for background work (ADR-055): module code never re-derives it from the state.
    """
    return (await writable_state(tenant_id, session)).allows_writes


async def require_writable(tenant_id: uuid.UUID, session: AsyncSession | None = None) -> Status:
    """403 `read_only_mode` (params: reason, labelled `entitlement_reason.*`) unless writable."""
    return await _service().require_writable(tenant_id, session)


async def _write_state_port(
    tenant_id: uuid.UUID, session: AsyncSession | None
) -> WriteState | None:
    """The check app/shared/tenants.py asks (None: no entitlement service in this process)."""
    service = installed()
    if service is None:
        return None
    status = await service.writable_state(tenant_id, session)
    return WriteState(
        writable=status.allows_writes,
        state=status.state.value,
        reason=None if status.allows_writes else _reason_of(status),
    )


def _reason_of(status: Status) -> str:
    return (status.reason or StateReason.NO_ENTITLEMENT).value


# Workers run discover_modules() without the startup hooks, so the port is registered at import.
register_write_state(_write_state_port)


def plans_assignable(settings: "Settings") -> bool:
    """Whether a plan may be assigned here: only a dev build whose entitlements come from plans.

    The installer's CI rehearsal assigns one (as seed_dev does). A release image is never a dev
    build and always reads its licence file, so it is always refused. The provider choice stays
    inside this module (CLAUDE.md rule f).
    """
    return is_dev_build() and settings.entitlement_provider == "subscription"


async def forget_entitlement(tenant_id: uuid.UUID) -> None:
    """Drop the tenant's cached entitlement now, in every process (the shared cache).

    The cache consumer does it on `licensing.entitlement.changed`, after the outbox relays the
    event; a caller that changed a plan and reads it at once (the installer's rehearsal plan)
    asks for it directly, so it never reads an entitlement cached before the change.
    """
    service = installed()
    if service is not None:
        await service.invalidate(tenant_id)


async def check_limit(session: AsyncSession, limit: LimitKey, adding: int = 1) -> LimitCheck:
    """Whether `adding` more fit (advisory only; use `reserve_capacity` before adding)."""
    return await _service().check_limit(session, limit, adding)


async def remaining(session: AsyncSession, limit: LimitKey) -> int | None:
    """How many more fit; None = unlimited."""
    return await _service().remaining(session, limit)


async def hold_limit(session: AsyncSession, limit: LimitKey) -> None:
    """Serialise additions to `limit` for the session's tenant until the transaction ends."""
    await _service().hold(session, limit)


async def reserve_capacity(
    session: AsyncSession, limit: LimitKey, adding: int = 1, *, code: str | None = None
) -> LimitCheck:
    """Race-safe check before adding counted records in this transaction (403 when full)."""
    return await _service().reserve(session, limit, adding, code=code)


async def summary(session: AsyncSession, *, show_usage: bool, is_admin: bool) -> Summary:
    """Edition, features, limits with usage, state and term."""
    return await _service().summary(session, show_usage=show_usage, is_admin=is_admin)


async def entitled_features(
    tenant_id: uuid.UUID, session: AsyncSession | None = None
) -> frozenset[str]:
    """Feature keys the tenant's plan includes (for compiling permissions, WP-016)."""
    entitlement = await _service().entitlement(tenant_id, session)
    return frozenset(str(f) for f in entitlement.features)


module = ModuleSpec(
    name="licensing",
    routers=[router],
    on_startup=[_startup],
    on_shutdown=[_shutdown],
    events=EVENTS,
    consumers=[CACHE_INVALIDATION],
    realtime=REALTIME_ROUTES,
    # Who sees licence warnings (and, later, imports licences).
    permissions=[PermissionSpec("licence.manage")],
    # REQ-ADM-110: limit and expiry warnings, hourly (D-201: kept in read-only mode).
    # D-201: licence warnings keep running under a read-only licence (an admin most needs them
    # then); the sweep walks each_tenant with this declaration.
    schedules=[
        ScheduleSpec(
            WARNINGS_SCHEDULE,
            3600,
            warning_sweep,
            when_read_only=WARNINGS_WHEN_READ_ONLY,
        )
    ],
)


__all__ = [
    "ACTIVATION_COMMANDS",
    "LICENCE_CHECK_EVERY_SECONDS",
    "ActivationError",
    "Edition",
    "Entitlement",
    "EntitlementService",
    "EntitlementState",
    "Feature",
    "LicenceImportRefused",
    "LimitCheck",
    "LimitKey",
    "StaticProvider",
    "Status",
    "SubscriptionPlan",
    "Term",
    "apply_subscription",
    "check_limit",
    "current_state",
    "current_subscription",
    "entitled_features",
    "forget_entitlement",
    "has_feature",
    "hold_limit",
    "import_licence",
    "licence_refusal",
    "may_write",
    "module",
    "plans_assignable",
    "remaining",
    "require_feature",
    "require_writable",
    "reserve_capacity",
    "run_activation",
    "run_licence_check",
    "start_service",
    "start_worker_service",
    "summary",
    "writable_state",
]
