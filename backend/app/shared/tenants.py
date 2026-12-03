"""Read-only licences and background work (ADR-055, D-201): one way to walk tenants.

architecture.md §13: in read-only mode "users can view and export their data; no new tickets or
changes". HTTP enforces that in the route gate. Background work (schedules, consumers, Temporal
activities) declares what it does for a tenant whose licence does not allow writes:

    Keep("D-201: inbound mail is intake")      runs as normal (an explicit, reviewed exception)
    Skip(PausedCategory.TOPOLOGY_IMPORT)       not run for that tenant; listed on the banner
    Refuse(PausedCategory.QUEUED_JOBS)         run, but each queued job is refused with a
                                               labelled reason and can be re-run on restore

A schedule handler walks tenants with `each_tenant(database, purpose=..., when_read_only=...)`;
the argument has no default, so every caller decides. Consumers declare
`ConsumerSpec.when_read_only` and the consumer runner applies it (workers/consumers/runner.py).

Shared code never imports a module (the layers contract), so the licensing module registers the
licence check here at import (`register_write_state`) and the audit module registers the
recorder of skipped events (`register_skip_recorder`). See docs/architecture/entitlements.md,
"Read-only mode and background work".
"""

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import overload

from opentelemetry import metrics
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import Database
from app.core.logging import get_logger

log = get_logger(__name__)
_meter = metrics.get_meter("supportx.read_only")
# supportx_read_only_skipped_runs_total{purpose,category} in Prometheus (ADR-055 §8).
_skipped_runs = _meter.create_counter(
    "supportx.read_only.skipped_runs",
    unit="{run}",
    description="Tenant runs of background work skipped because the licence is read-only",
)

# ADR-055 §6: an action whose moment passed more than this long ago, while the tenant was
# read-only, is not run on restore (recorded as "skipped while read-only" instead).
RESTORE_WINDOW = timedelta(hours=24)
REFUSED_CODE = "read_only_mode"  # the same code the HTTP gate uses (labels: errors.read_only_mode)
_REASON_PREFIXES = ("D-201", "ADR-055")
_REASON_MAX = 200


class PausedCategory(StrEnum):
    """What pauses while the licence is read-only, as the admin banner lists it (D-201)."""

    REPORTS = "reports"
    SURVEYS = "surveys"
    AI = "ai"
    AUTOMATIONS = "automations"
    TOPOLOGY_IMPORT = "topology_import"
    REMINDERS = "reminders"
    QUEUED_JOBS = "queued_jobs"
    SLA_ACTIONS = "sla_actions"


class ReadOnlyPolicyError(ValueError):
    """A policy declared wrongly. Always a programming error."""


@dataclass(frozen=True)
class Keep:
    """Runs as normal for a read-only tenant: an exception D-201 lists, named in `reason`."""

    reason: str

    def __post_init__(self) -> None:
        """The reason names the decision that allows it (D-201 or ADR-055)."""
        if not self.reason.startswith(_REASON_PREFIXES) or len(self.reason) > _REASON_MAX:
            msg = f"Keep reason {self.reason!r} must start with D-201 or ADR-055"
            raise ReadOnlyPolicyError(msg)


@dataclass(frozen=True)
class Skip:
    """Not run for a read-only tenant; the banner lists `category` as paused."""

    category: PausedCategory

    def __post_init__(self) -> None:
        """Only a known category (the banner and its labels list them)."""
        try:  # a plain code is accepted and stored as the enum
            object.__setattr__(self, "category", PausedCategory(self.category))
        except ValueError:
            msg = f"Skip category {self.category!r} is not a PausedCategory"
            raise ReadOnlyPolicyError(msg) from None


@dataclass(frozen=True)
class Refuse:
    """Run for every tenant, but a read-only tenant's work is refused with a labelled reason.

    For queued-job runners (imports, bulk jobs): each job claimed for a `TenantTurn` that is not
    writable is marked refused with `turn.refusal()`, and the admin can re-run it on restore.
    """

    category: PausedCategory

    def __post_init__(self) -> None:
        """Only a known category."""
        try:  # a plain code is accepted and stored as the enum
            object.__setattr__(self, "category", PausedCategory(self.category))
        except ValueError:
            msg = f"Refuse category {self.category!r} is not a PausedCategory"
            raise ReadOnlyPolicyError(msg) from None


ReadOnly = Keep | Skip | Refuse


@dataclass(frozen=True)
class WriteState:
    """Whether a tenant may write now; `state` and `reason` are licence codes (labelled)."""

    writable: bool
    state: str | None = None  # None: no licence check here (writable by default, warned)
    reason: str | None = None


_UNKNOWN = WriteState(writable=True)
WriteStatePort = Callable[[uuid.UUID, AsyncSession | None], Awaitable[WriteState | None]]


class ReadOnlyRefused(Exception):
    """A queued job refused because the tenant's licence is read-only (re-runnable on restore).

    `code` and `params` are what the job stores and the UI labels (`errors.read_only_mode`,
    `entitlement_reason.<reason>`, `read_only_paused.<category>`): no free text.
    """

    code = REFUSED_CODE

    def __init__(self, category: PausedCategory, state: str | None, reason: str | None) -> None:
        """With the category paused and the licence state and reason."""
        super().__init__(f"{REFUSED_CODE}: {category}")
        self.category = category
        self.state = state
        self.reason = reason

    @property
    def params(self) -> dict[str, str]:
        """Codes only, for the job's stored error."""
        out = {"category": self.category.value}
        if self.reason is not None:
            out["reason"] = self.reason
        return out


@dataclass(frozen=True)
class TenantTurn:
    """One tenant for a `Refuse` walk: the runner still runs, and refuses when not writable."""

    tenant_id: uuid.UUID
    writable: bool
    state: str | None
    reason: str | None
    category: PausedCategory

    def refusal(self) -> ReadOnlyRefused:
        """The labelled refusal to store on each job claimed in this turn."""
        return ReadOnlyRefused(self.category, self.state, self.reason)


# --- the licence port (registered by the licensing module at import) -----------------------------

_write_state: list[WriteStatePort] = []
_warned: set[str] = set()


def register_write_state(port: WriteStatePort) -> None:
    """The licensing module's check: the tenant's write state (None: no service installed)."""
    _write_state[:] = [port]


def unregister_write_state() -> None:
    """Forget the port (tests)."""
    _write_state.clear()


def _warn_once(event: str) -> None:
    if event not in _warned:
        _warned.add(event)
        log.warning(event)


async def write_state(tenant_id: uuid.UUID, session: AsyncSession | None = None) -> WriteState:
    """The tenant's write state through the registered port.

    No port (licensing not imported) or no entitlement service in this process: writable, with
    one warning per process. HTTP fails closed on its own; background work that cannot know the
    licence keeps running rather than silently stop every tenant's work.
    """
    if not _write_state:
        _warn_once("read_only_port_missing")
        return _UNKNOWN
    found = await _write_state[0](tenant_id, session)
    if found is None:
        _warn_once("read_only_state_unknown")
        return _UNKNOWN
    return found


# --- walking tenants ------------------------------------------------------------------------------

# (purpose, tenant) -> last writable seen, so a state change is logged once per process, not
# once per run (ADR-055 §2).
_last_seen: dict[tuple[str, uuid.UUID], bool] = {}


def _note(purpose: str, tenant: uuid.UUID, state: WriteState, policy: Skip | Refuse) -> None:
    key = (purpose, tenant)
    before = _last_seen.get(key)
    _last_seen[key] = state.writable
    if not state.writable and before is not False:
        log.info(
            "read_only_tenant_skipped" if isinstance(policy, Skip) else "read_only_tenant_refused",
            purpose=purpose,
            tenant_id=str(tenant),
            state=state.state,
            reason=state.reason,
            category=policy.category.value,
        )
    elif state.writable and before is False:
        log.info("read_only_tenant_resumed", purpose=purpose, tenant_id=str(tenant))
    if not state.writable and isinstance(policy, Skip):
        _skipped_runs.add(1, {"purpose": purpose, "category": policy.category.value})


# A schedule's declared policy by name (ScheduleSpec records it): each_tenant refuses a walk whose
# policy differs from its schedule's, so the declaration and the handler can't drift (lane C's
# #692 review). A purpose that is no schedule (tests, one-off jobs) is not checked here.
_declared: dict[str, ReadOnly] = {}


def declare(purpose: str, policy: ReadOnly) -> None:
    """Record schedule `purpose`'s policy (ScheduleSpec, at declaration)."""
    _declared[purpose] = policy


async def tenant_ids(database: Database) -> list[uuid.UUID]:
    """Every tenant, from the platform list; the session is closed before this returns."""
    async with database.platform_session() as session:
        return list((await session.scalars(text("SELECT audit_tenant_ids()"))).all())


@overload
def each_tenant(
    database: Database, *, purpose: str, when_read_only: Keep | Skip
) -> AsyncIterator[uuid.UUID]: ...


@overload
def each_tenant(
    database: Database, *, purpose: str, when_read_only: Refuse
) -> AsyncIterator[TenantTurn]: ...


async def each_tenant(
    database: Database, *, purpose: str, when_read_only: ReadOnly
) -> AsyncIterator[uuid.UUID | TenantTurn]:
    """Each tenant background work `purpose` (a schedule name) should run for.

    Keep: every tenant ID. Skip: the IDs of writable tenants only (active or grace). Refuse: a
    `TenantTurn` for every tenant, saying whether it may write. The platform session is closed
    before the first yield, so the caller opens its own tenant session per tenant.

    A tenant whose state can't be read right now is left out of this run (logged), never
    refused: the next run asks again.
    """
    declared = _declared.get(purpose)
    if declared is not None and declared != when_read_only:
        msg = f"{purpose!r} walks with {when_read_only!r} but its schedule declares {declared!r}"
        raise ReadOnlyPolicyError(msg)
    tenants = await tenant_ids(database)
    for tenant in tenants:
        if isinstance(when_read_only, Keep):
            yield tenant
            continue
        try:
            state = await write_state(tenant)
        except Exception:  # noqa: BLE001 - one tenant's unknown state must not stop the others
            log.warning("read_only_state_failed", purpose=purpose, tenant_id=str(tenant))
            continue
        _note(purpose, tenant, state, when_read_only)
        if isinstance(when_read_only, Refuse):
            yield TenantTurn(
                tenant, state.writable, state.state, state.reason, when_read_only.category
            )
        elif state.writable:
            yield tenant


def stale_on_restore(due_at: datetime, now: datetime) -> bool:
    """Whether an action due at `due_at` is too old to run now (ADR-055 §6: 24 hours)."""
    return now - due_at > RESTORE_WINDOW


# --- skipped events (the consumer runner; the recorder is registered by audit) --------------------


@dataclass(frozen=True)
class SkippedEvent:
    """An event a consumer did not handle because the tenant was read-only. IDs and codes only."""

    consumer: str
    event_id: uuid.UUID
    event_type: str
    category: PausedCategory
    state: str | None


SkipRecorder = Callable[[AsyncSession, SkippedEvent], Awaitable[None]]
_skip_recorder: list[SkipRecorder] = []


def register_skip_recorder(recorder: SkipRecorder) -> None:
    """The audit module's system-log writer for skipped events."""
    _skip_recorder[:] = [recorder]


def unregister_skip_recorder() -> None:
    """Forget the recorder (tests)."""
    _skip_recorder.clear()


async def record_skipped_event(session: AsyncSession, skipped: SkippedEvent) -> None:
    """Write the skip to the system log in the claim's transaction (no recorder: warn once).

    The event's ID and type are also kept on its `processed_events` claim (outcome
    `skipped_read_only`), so each one stays findable even where the log line is coalesced.
    """
    if not _skip_recorder:
        _warn_once("read_only_skip_recorder_missing")
        return
    await _skip_recorder[0](session, skipped)
