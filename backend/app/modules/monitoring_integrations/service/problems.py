"""MonetX problems into incidents (WP-053 S7a; REQ-INT-043, -044; ADR-017: MonetX decides).

Two ways in, one handler:
- **The signed webhook** (`receive`): MonetX posts problems to
  `/api/v1/monitoring/webhooks/{tenant_id}/{connection_id}`. The tenant comes only from the URL:
  its own session is opened and the connection looked up under ordinary RLS (no cross-tenant
  read). The body is signed with the connection's webhook secret by the shared scheme
  (`app/shared/crypto/signing.py`: HMAC-SHA256 over `timestamp.body`, constant-time, two secrets
  during a rotation, ±5 minutes). Each delivery ID is remembered for a day, so a repeat is a
  no-op. Every unverified delivery (a malformed ID, an unknown or unlicensed tenant, an unknown or
  other tenant's connection, no secret, a bad signature, an old timestamp) gets the **same** fixed
  401 (`WebhookRefused`), with the HMAC computed every time (a dummy key when there's nothing to
  check against). The answer says nothing; the timing is close but not uniform (a known
  connection costs a query and a decrypt), and the IDs are in the URL anyway. A refusal on a known
  connection is counted in that tenant's system log (coalesced) for the security overview.
- **The catch-up** (`problems_schedule`): every 5 minutes, each connection with an enabled policy
  reads problems changed since its cursor (never more than 7 days back), so a missed webhook is
  never a missed incident.

**The handler** (`handle`) is idempotent by (connection, external ID, version): an equal or older
version changes nothing. It runs in a session **as the policy's service account**
(`TenantContext(tenant, user_id=account)`, lane A's contract) and hands the incident to work
items' entry point (`incident_port`). It never re-creates an incident: once a problem has an
incident, only that incident's update and recovery are ever asked, and the entry point answers
`closed_noop` or `record_deleted` for one a person closed or deleted.

Until the entry point is registered (#647), both ways in refuse with
`monitoring_incidents_not_available` and store nothing.
"""

import json
import threading
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from opentelemetry import metrics
from opentelemetry.metrics import CallbackOptions, Observation
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import SESSION_TENANT_KEY, Database
from app.core.errors import AppError, ServiceUnavailable
from app.core.logging import get_logger
from app.core.tenancy import TenantContext
from app.core.valkey import client as valkey_client
from app.modules import integrations, licensing
from app.modules.audit import (
    SystemLogCode,
    SystemLogEntryIn,
    SystemLogSeverity,
    record_system_coalesced,
)
from app.modules.identity_access import Subject, subject_for
from app.modules.monitoring_integrations.domain import problems as rules
from app.modules.monitoring_integrations.domain.monitoring import incident_site
from app.modules.monitoring_integrations.domain.problems import Decision, Problem, ProblemState
from app.modules.monitoring_integrations.events import ProblemHandled
from app.modules.monitoring_integrations.infra.models import (
    MonitoredDevice,
    MonitoringConnection,
    MonitoringPolicy,
    MonitoringProblem,
)
from app.modules.monitoring_integrations.infra.monetx_client import MonitoringUnavailableError
from app.modules.monitoring_integrations.service import incident_port
from app.modules.monitoring_integrations.service.connections import (
    FEATURE,
    OWNER_KIND,
    client_for,
)
from app.modules.monitoring_integrations.service.incident_port import (
    NOTE_OPENED,
    IncidentRef,
    IncidentRefused,
    NewIncident,
)
from app.shared.crypto import signing
from app.shared.events import record_event

log = get_logger(__name__)
_meter = metrics.get_meter("supportx.monitoring_integrations")
_delay = _meter.create_histogram(
    "monitoring_problem_to_incident_seconds",
    unit="s",
    description="From MonetX opening a problem to SupportX making its incident (WP-053 S7a).",
)
# How far the problem catch-up is behind: ONE unlabelled value, the oldest connection's (WP-014b,
# the coordinator 2026-12-06: no connection or tenant ID on a metric; per-connection detail is on
# the MonetX connection screen). This process remembers each connection's last read, and the
# gauge reports the oldest of those it heard of within NOTED_FOR, so a deleted or moved
# connection drops out instead of holding the value up forever.
NOTED_FOR = timedelta(minutes=10)
_cursor_reads: dict[uuid.UUID, tuple[datetime, datetime]] = {}  # id -> (read at, noted at)
# The scrape runs on the metrics server's thread while the event loop notes reads (#763 review).
_cursor_lock = threading.Lock()


def note_cursor_read(connection_id: uuid.UUID, read_at: datetime, now: datetime) -> None:
    """Remember a connection's last catch-up read (never exported by ID)."""
    with _cursor_lock:
        _cursor_reads[connection_id] = (read_at, now)


def oldest_cursor_age(now: datetime) -> float | None:
    """Seconds since the oldest recently noted connection read; None when none is noted."""
    with _cursor_lock:
        for key in [k for k, (_, noted) in _cursor_reads.items() if now - noted > NOTED_FOR]:
            del _cursor_reads[key]
        if not _cursor_reads:
            return None
        oldest = min(read for read, _ in _cursor_reads.values())
    return max(0.0, (now - oldest).total_seconds())


def _observe_cursor_age(_options: CallbackOptions) -> Iterable[Observation]:
    age = oldest_cursor_age(datetime.now(UTC))
    if age is not None:
        yield Observation(age)


_meter.create_observable_gauge(
    "monitoring_problems_cursor_age_seconds",
    callbacks=[_observe_cursor_age],
    unit="s",
    description="How far the oldest connection's problem catch-up is behind (WP-053 S7a).",
)

WEBHOOK_ROLE = "webhook_signing"  # the secret store's role for the webhook secret
WEBHOOK_PREVIOUS_ROLE = "webhook_previous"  # the role column is varchar(20)
DELIVERY_HEADER = "X-MonetX-Delivery"  # MonetX's delivery ID (an assumption until its docs, D-172)
BODY_MAX = 64 * 1024
PROBLEMS_PER_DELIVERY_MAX = 100
DELIVERY_ID_MAX = 200
REPLAY_SECONDS = 24 * 3600
CATCH_UP_EVERY = timedelta(minutes=5)
CURSOR_OVERLAP = timedelta(minutes=1)  # re-read a little: the handler is idempotent
REFUSED = "monitoring_webhook_refused"  # the one fixed 401 code


class WebhookRefused(Exception):
    """A webhook that isn't verified (signature, time or connection): always the same 401."""


class WebhookInvalid(Exception):
    """A verified delivery whose body isn't a problem list (a 400 code, never the body)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def not_available() -> ServiceUnavailable:
    """No entry point into incidents yet (#647): nothing is made, nothing is stored."""
    return ServiceUnavailable(code=incident_port.NOT_AVAILABLE)


# --- delivery replay (Valkey; one process's memory without it, and in tests) ------------------


class ReplayStore(Protocol):
    """Remembers delivery IDs for a day."""

    async def seen(self, key: str) -> bool:
        """Whether this delivery was handled already."""
        ...

    async def remember(self, key: str, seconds: int) -> None:
        """Mark it handled, for `seconds`."""
        ...


class MemoryReplay:
    """One process's memory (no Valkey configured, and tests)."""

    def __init__(self) -> None:
        self._keys: dict[str, float] = {}

    async def seen(self, key: str) -> bool:
        """Whether it was remembered and hasn't run out."""
        until = self._keys.get(key)
        return until is not None and until > datetime.now(UTC).timestamp()

    async def remember(self, key: str, seconds: int) -> None:
        """Remember it."""
        self._keys[key] = datetime.now(UTC).timestamp() + seconds


class ValkeyReplay:
    """The shared memory: every API process sees the same delivery IDs."""

    def __init__(self, client: Any, prefix: str) -> None:  # noqa: ANN401 - valkey-py's client
        self._client = client
        self._prefix = f"{prefix}monitoring:delivery:"

    async def seen(self, key: str) -> bool:
        """Whether the key is there."""
        return bool(await self._client.exists(self._prefix + key))

    async def remember(self, key: str, seconds: int) -> None:
        """Set it with its expiry."""
        await self._client.set(self._prefix + key, "1", ex=seconds)


_REPLAY: list[ReplayStore] = [MemoryReplay()]


def use_replay(store: ReplayStore | None) -> None:
    """Startup (Valkey) and tests: the store to use; None goes back to this process's memory."""
    _REPLAY[:] = [store or MemoryReplay()]


def ensure_replay(settings: Settings) -> None:
    """Use Valkey for delivery IDs once it's configured."""
    if settings.valkey_url is None or isinstance(_REPLAY[0], ValkeyReplay):
        return
    use_replay(ValkeyReplay(valkey_client(settings), settings.valkey_key_prefix))


# --- the handler ----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Handled:
    """What one problem's version came to (codes and IDs)."""

    decision: Decision
    work_item_id: uuid.UUID | None = None
    refusal_code: str | None = None


_DECISIONS: Mapping[str, Decision] = {
    "created": Decision.CREATED,
    "exists": Decision.CREATED,
    "updated": Decision.UPDATED,
    "resolved": Decision.RESOLVED,
    "noted": Decision.NOTED,
    "closed_noop": Decision.CLOSED_NOOP,
    "record_deleted": Decision.RECORD_DELETED,
    "stale_version": Decision.STALE_VERSION,
}


def _decision_of(ref: IncidentRef | None) -> Decision:
    if ref is None:
        return Decision.RECORD_DELETED  # the entry point no longer knows the key
    return _DECISIONS.get(ref.decision, Decision.REFUSED)


async def _mapped(
    session: AsyncSession, connection_id: uuid.UUID, device_ids: Sequence[str]
) -> tuple[list[uuid.UUID], list[str]]:
    """The CIs of the problem's devices that the topology import mapped (unmapped: none).

    And their MonetX host groups as S6's import last saw them (D-194's group mapping).
    """
    if not device_ids:
        return [], []
    rows = (
        await session.execute(
            select(MonitoredDevice.ci_id, MonitoredDevice.host_group)
            .where(
                MonitoredDevice.connection_id == connection_id,
                MonitoredDevice.external_id.in_(list(device_ids)),
            )
            .order_by(MonitoredDevice.external_id)
        )
    ).all()
    cis = list(dict.fromkeys(r.ci_id for r in rows))
    groups = list(dict.fromkeys(r.host_group for r in rows if r.host_group))
    return cis, groups


async def _row(
    session: AsyncSession, connection_id: uuid.UUID, external_id: str
) -> MonitoringProblem | None:
    found: MonitoringProblem | None = await session.scalar(
        select(MonitoringProblem)
        .where(
            MonitoringProblem.connection_id == connection_id,
            MonitoringProblem.external_id == external_id,
        )
        .with_for_update()
    )
    return found


def _store(  # noqa: PLR0913, PLR0917 - the row, the problem and what came of it, explicit
    session: AsyncSession,
    row: MonitoringProblem | None,
    connection_id: uuid.UUID,
    problem: Problem,
    handled: Handled,
    now: datetime,
) -> MonitoringProblem:
    if row is None:
        # The tenant is the session's own (set by `tenant_session`, never the delivery's data):
        # RLS refuses any other, and a bare `session.add` doesn't fill it (#660's first DB run).
        tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
        row = MonitoringProblem(
            tenant_id=tenant,
            connection_id=connection_id,
            external_id=problem.external_id,
            seen_at=now,
        )
        session.add(row)
    row.version = problem.version
    row.state = problem.state.value
    row.severity = problem.severity.value
    row.category = problem.category
    row.device_ids = list(problem.device_ids)
    row.groups = list(problem.groups)
    row.decision = handled.decision.value
    row.refusal_code = handled.refusal_code
    row.opened_at = row.opened_at or problem.opened_at
    row.seen_at = now
    if handled.work_item_id is not None:
        row.work_item_id = handled.work_item_id
    return row


async def _first_incident(  # noqa: PLR0913, PLR0917 - the session, who, the policy and the problem
    session: AsyncSession,
    actor: Subject,
    connection: MonitoringConnection,
    policy: MonitoringPolicy,
    problem: Problem,
    now: datetime,
) -> Handled:
    entry = incident_port.incident_entry()
    if entry is None:
        raise not_available()
    if problem.state is ProblemState.RECOVERED:
        return Handled(Decision.RECOVERED_UNSEEN)  # recovered before it ever made an incident
    rules_ = rules.policy_from(policy.rules or {})
    ci_ids, host_groups = await _mapped(session, connection.id, problem.device_ids)
    # D-194: every problem makes an incident; the devices' host groups (S6's data) pick the
    # support group, then the problem's own, else the fallback.
    group_id = rules_.group_of([*host_groups, *problem.groups])
    # INT-045: the same groups, through the connection's site map, pick the incident's site
    # (first match), else the policy's default site. Never changed by a later version.
    site = incident_site(
        connection.site_map or {},
        host_groups,
        problem.groups,
        str(policy.default_site_id) if policy.default_site_id else None,
    )
    if rules_.template_id is None:
        return Handled(Decision.REFUSED, refusal_code="template_unusable")
    try:
        ref = await entry.create(
            session,
            actor,
            NewIncident(
                connection_id=connection.id,
                external_id=problem.external_id,
                version=problem.version,
                template_id=rules_.template_id,
                priority=rules_.priority_of(problem.severity),
                group_id=group_id,
                ci_ids=ci_ids,
                subject=problem.title,
                opened_at=problem.opened_at or now,
                requester_id=policy.default_requester_id,
                problem_code=rules.kind_of(problem).value,
                note_codes=(NOTE_OPENED,),
                site_id=_uuid(site) if site else None,
            ),
        )
    except IncidentRefused as refused:
        return Handled(Decision.REFUSED, refusal_code=refused.code)
    except AppError as error:  # the account's own rights, refused as for anyone
        return Handled(Decision.REFUSED, refusal_code=error.instance_code)  # the raise site's code
    if ref.created and problem.opened_at is not None:
        # No connection label (WP-014b): a tenant-owned ID, and series per connection.
        _delay.record(max(0.0, (now - problem.opened_at).total_seconds()))
    return Handled(_decision_of(ref), ref.record_id)


async def _later_version(  # noqa: PLR0913, PLR0917 - the session, who, the policy, the problem, the row
    session: AsyncSession,
    actor: Subject,
    connection: MonitoringConnection,
    policy: MonitoringPolicy,
    problem: Problem,
    now: datetime,
) -> Handled:
    entry = incident_port.incident_entry()
    if entry is None:
        raise not_available()
    rules_ = rules.policy_from(policy.rules or {})
    try:
        if problem.state is ProblemState.RECOVERED:
            ref = await entry.recovered(
                session,
                actor,
                connection_id=connection.id,
                external_id=problem.external_id,
                version=problem.version,
                recovered_at=problem.recovered_at or now,
                resolve=rules_.resolve_on_recovery,
            )
        else:
            ref = await entry.update(
                session,
                actor,
                connection_id=connection.id,
                external_id=problem.external_id,
                version=problem.version,
                priority=rules_.priority_of(problem.severity),
                subject=problem.title or None,
            )
    except IncidentRefused as refused:
        return Handled(Decision.REFUSED, refusal_code=refused.code)
    except AppError as error:
        return Handled(Decision.REFUSED, refusal_code=error.instance_code)  # the raise site's code
    return Handled(_decision_of(ref), ref.record_id if ref is not None else None)


async def handle(  # noqa: PLR0913, PLR0917 - the session, who, the connection, the policy, the problem
    session: AsyncSession,
    actor: Subject | None,
    connection: MonitoringConnection,
    policy: MonitoringPolicy | None,
    problem: Problem,
    now: datetime,
) -> Decision:
    """One problem's version, once: decide, hand it to the entry point, keep the outcome."""
    row = await _row(session, connection.id, problem.external_id)
    if row is not None and not rules.is_newer(problem.version, row.version):
        return Decision.STALE_VERSION  # nothing changes, not even the row
    if actor is None or policy is None or not policy.enabled:
        handled = Handled(Decision.NO_POLICY)  # kept, so an admin sees why: nobody acts
    elif row is None or row.work_item_id is None:
        handled = await _first_incident(session, actor, connection, policy, problem, now)
    else:
        handled = await _later_version(session, actor, connection, policy, problem, now)
    stored = _store(session, row, connection.id, problem, handled, now)
    await session.flush()
    await record_event(
        session,
        ProblemHandled(
            connection_id=connection.id,
            problem_id=stored.id,
            version=problem.version,
            decision=handled.decision.value,
            work_item_id=stored.work_item_id,
        ),
        aggregate_id=stored.id,
    )
    return handled.decision


# --- the webhook --------------------------------------------------------------------------------


# Checked when there's nothing real to check against (a malformed or unknown tenant or
# connection, no secret set): the HMAC is still computed, so a refusal costs roughly what a bad
# signature does (the coordinator's #660 ruling). Not uniform: a known connection adds a query and
# a decrypt; its IDs are in the URL, not secrets. The key isn't a secret either: it never
# verifies anything (`_verified` refuses it).
DUMMY_KEY = b"supportx-monitoring-webhook-no-secret"


def _uuid(raw: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(raw)
    except ValueError:
        return None


def _verified(
    secrets: Sequence[bytes], headers: Mapping[str, str], body: bytes, now: datetime
) -> bool:
    """The signature check, always run: with no secret, against the dummy key, then refused."""
    checked = signing.verify(list(secrets) or [DUMMY_KEY], headers, body, now=int(now.timestamp()))
    return checked and bool(secrets)


async def _secrets(
    session: AsyncSession, settings: Settings, row: MonitoringConnection, now: datetime
) -> list[bytes]:
    """The secrets a delivery may be signed with (two-secret rotation).

    The current one, and the previous one while its overlap lasts.
    """
    refs = [row.webhook_secret_ref]
    if row.webhook_previous_until is not None and row.webhook_previous_until > now:
        refs.append(row.webhook_previous_ref)
    found: list[bytes] = []
    for ref in refs:
        value = await integrations.read_connector_secret(
            session, settings, ref, owner_kind=OWNER_KIND, owner_id=row.id
        )
        if value:
            found.append(value.encode())
    return found


async def _policy(session: AsyncSession, connection_id: uuid.UUID) -> MonitoringPolicy | None:
    found: MonitoringPolicy | None = await session.scalar(
        select(MonitoringPolicy).where(
            MonitoringPolicy.connection_id == connection_id,
            MonitoringPolicy.deleted_at.is_(None),
        )
    )
    return found


async def _count_refusal(database: Database, tenant: uuid.UUID, connection_id: uuid.UUID) -> None:
    """A refused delivery on a known connection: the tenant's system log (one an hour)."""
    try:
        async with database.tenant_session(TenantContext(tenant)) as session:
            await record_system_coalesced(
                session,
                SystemLogEntryIn(
                    module="monitoring_integrations",
                    code=SystemLogCode.MONITORING_WEBHOOK_REFUSED,
                    severity=SystemLogSeverity.WARNING,
                    params={"connection_id": str(connection_id)},
                ),
            )
    except Exception:  # pragma: no cover - a count must never turn a 401 into a 500
        log.exception("monitoring_webhook_refusal_not_counted")


def _problems_of(body: bytes) -> list[Mapping[str, Any]]:
    """The delivery's problems: `{"problems": [...]}`, at most 100 (else a 422 code)."""
    try:
        data = json.loads(body)
    except ValueError:
        raise WebhookInvalid("monitoring_webhook_body_invalid") from None  # noqa: EM101 - a code
    items = data.get("problems") if isinstance(data, Mapping) else None
    if not isinstance(items, list) or len(items) > PROBLEMS_PER_DELIVERY_MAX:
        raise WebhookInvalid("monitoring_webhook_body_invalid")  # noqa: EM101 - a code
    return [i for i in items if isinstance(i, Mapping)]


async def _known(
    database: Database,
    settings: Settings,
    tenant: uuid.UUID,
    connection_id: uuid.UUID,
    at: datetime,
) -> tuple[list[bytes], MonitoringPolicy | None]:
    """The connection's secrets and policy, looked up in **its tenant's own session** under RLS.

    The tenant comes only from the URL (parsed as a UUID): no secret is found for a connection
    of another tenant, a removed or disabled one, or a tenant without MonetX in its plan.

    A read-only licence still receives: MonetX alerts are intake (D-201, ADR-055 §5), which the
    read-only state doesn't stop; it blocks people's edits, not what arrives.
    """
    if not await licensing.has_feature(tenant, FEATURE):
        return [], None  # unlicensed: refused like an unknown connection (the HMAC still runs)
    async with database.tenant_session(TenantContext(tenant)) as session:
        row = await session.scalar(
            select(MonitoringConnection).where(
                MonitoringConnection.id == connection_id,
                MonitoringConnection.deleted_at.is_(None),
                MonitoringConnection.enabled,
            )
        )
        if row is None:
            return [], None
        return await _secrets(session, settings, row, at), await _policy(session, connection_id)


async def receive(  # noqa: PLR0913, PLR0917 - the delivery's parts, explicit
    database: Database,
    settings: Settings,
    tenant_raw: str,
    connection_raw: str,
    headers: Mapping[str, str],
    body: bytes,
    *,
    now: datetime | None = None,
) -> int:
    """Verify and handle one delivery; how many problems it carried (a repeat: 0).

    The URL names the tenant and the connection (the coordinator's #660 ruling: no cross-tenant
    lookup). `WebhookRefused` for anything unverified: a malformed ID, an unknown or unlicensed
    tenant, an unknown, disabled or other tenant's connection, no secret, a bad signature, an old
    timestamp. One answer, and the HMAC is computed every time. `WebhookInvalid` for a verified
    body that isn't a problem list; `not_available()` without the entry point.
    """
    at = now or datetime.now(UTC)
    tenant, connection_id = _uuid(tenant_raw), _uuid(connection_raw)
    secrets: list[bytes] = []
    policy: MonitoringPolicy | None = None
    if tenant is not None and connection_id is not None and len(body) <= BODY_MAX:
        secrets, policy = await _known(database, settings, tenant, connection_id, at)
    if not _verified(secrets, headers, body, at):
        if secrets and tenant is not None and connection_id is not None:
            await _count_refusal(database, tenant, connection_id)  # a known connection's refusal
        raise WebhookRefused
    if tenant is None or connection_id is None:  # unreachable: a secret needs both IDs
        raise WebhookRefused
    if incident_port.incident_entry() is None:
        raise not_available()
    lowered = {k.lower(): v for k, v in headers.items()}
    delivery = lowered.get(DELIVERY_HEADER.lower(), "")
    key = f"{connection_id}:{delivery}" if 0 < len(delivery) <= DELIVERY_ID_MAX else None
    if key is not None and await _REPLAY[0].seen(key):
        return 0  # a repeat: already handled
    items = _problems_of(body)
    await handle_items(database, tenant, connection_id, policy, items, at)
    if key is not None:
        await _REPLAY[0].remember(key, REPLAY_SECONDS)
    return len(items)


async def handle_items(  # noqa: PLR0913, PLR0917 - where, who and what, explicit
    database: Database,
    tenant: uuid.UUID,
    connection_id: uuid.UUID,
    policy: MonitoringPolicy | None,
    items: Sequence[Mapping[str, Any]],
    now: datetime,
) -> dict[str, int]:
    """Each problem in its own transaction, as the policy's service account; counts by decision.

    One bad item is skipped (`invalid`), never the rest. Without a policy (or its account) each
    problem is still kept, with `no_policy`, in a plain tenant session.
    """
    counts: dict[str, int] = {}
    account = policy.service_account_id if policy is not None and policy.enabled else None
    for item in items:
        try:
            problem = rules.parse(item)
        except rules.ProblemInvalid:
            counts["invalid"] = counts.get("invalid", 0) + 1
            continue
        context = TenantContext(tenant, user_id=account) if account else TenantContext(tenant)
        async with database.tenant_session(context) as session:
            connection = await session.get(MonitoringConnection, connection_id)
            if connection is None or connection.deleted_at is not None:
                break
            fresh_policy = await _policy(session, connection_id)
            actor = await subject_for(session, tenant, account) if account is not None else None
            decision = await handle(session, actor, connection, fresh_policy, problem, now)
        counts[decision.value] = counts.get(decision.value, 0) + 1
    return counts


# --- the catch-up -----------------------------------------------------------------------------


def _since(connection: MonitoringConnection, now: datetime) -> datetime:
    floor = now - timedelta(days=rules.CATCH_UP_DAYS)
    if connection.problems_cursor is None:
        return floor
    try:
        cursor = datetime.fromisoformat(connection.problems_cursor)
    except ValueError:
        return floor
    return max(floor, cursor - CURSOR_OVERLAP)


def due(connection: MonitoringConnection, now: datetime) -> bool:
    """Whether a connection's catch-up is due (every 5 minutes)."""
    read = connection.problems_read_at
    return read is None or now - read >= CATCH_UP_EVERY


async def catch_up(
    database: Database, settings: Settings, tenant: uuid.UUID, connection_id: uuid.UUID
) -> dict[str, int]:
    """Read problems changed since the cursor and handle each; the cursor moves on success.

    A tenant without MonetX in its plan is skipped: logged, nothing read, the cursor left where
    it is. A read-only licence still catches up: alerts are intake (D-201, ADR-055 §5).
    """
    if not await licensing.has_feature(tenant, FEATURE):
        log.info("monitoring_problems_skipped_not_licensed", tenant_id=str(tenant))
        return {}
    now = datetime.now(UTC)
    async with database.tenant_session(TenantContext(tenant)) as session:
        connection = await session.get(MonitoringConnection, connection_id)
        policy = await _policy(session, connection_id)
        if connection is None or policy is None or not policy.enabled:
            return {}
        since = _since(connection, now)
        try:
            items = await (await client_for(session, settings, connection)).problems(since)
        except MonitoringUnavailableError as error:
            connection.problems_read_at = now
            await record_system_coalesced(
                session,
                SystemLogEntryIn(
                    module="monitoring_integrations",
                    code=SystemLogCode.MONITORING_PROBLEMS_FAILED,
                    severity=SystemLogSeverity.WARNING,
                    params={"connection_id": str(connection_id), "reason": error.code},
                ),
            )
            return {}
    counts = await handle_items(database, tenant, connection_id, policy, items, now)
    async with database.tenant_session(TenantContext(tenant)) as session:
        connection = await session.get(MonitoringConnection, connection_id)
        if connection is not None:
            connection.problems_cursor = now.isoformat()
            connection.problems_read_at = now
    note_cursor_read(connection_id, now, now)
    return counts


async def problems_schedule(database: Database, settings: Settings) -> None:
    """Every 5 minutes: each tenant's due catch-ups (only with the entry point wired)."""
    if incident_port.incident_entry() is None:
        return  # no incidents can be made yet: nothing is read or stored
    now = datetime.now(UTC)
    async with database.platform_session() as session:
        tenants = list((await session.scalars(text("SELECT audit_tenant_ids()"))).all())
    for tenant in tenants:
        try:
            async with database.tenant_session(TenantContext(tenant)) as session:
                rows = list(
                    await session.scalars(
                        select(MonitoringConnection)
                        .join(
                            MonitoringPolicy,
                            MonitoringPolicy.connection_id == MonitoringConnection.id,
                        )
                        .where(
                            MonitoringConnection.deleted_at.is_(None),
                            MonitoringConnection.enabled,
                            MonitoringPolicy.deleted_at.is_(None),
                            MonitoringPolicy.enabled,
                        )
                    )
                )
                due_ids = []
                for row in rows:
                    if row.problems_read_at is not None:
                        note_cursor_read(row.id, row.problems_read_at, now)
                    if due(row, now):
                        due_ids.append(row.id)
            for connection_id in due_ids:
                await catch_up(database, settings, tenant, connection_id)
        except Exception:  # pragma: no cover - one tenant's failure must not stop the others
            log.exception("monitoring_problems_failed", tenant_id=str(tenant))


__all__ = [
    "BODY_MAX",
    "REFUSED",
    "Handled",
    "MemoryReplay",
    "WebhookInvalid",
    "WebhookRefused",
    "catch_up",
    "due",
    "ensure_replay",
    "handle",
    "handle_items",
    "problems_schedule",
    "receive",
    "use_replay",
]
