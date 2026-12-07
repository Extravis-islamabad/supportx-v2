"""Tenant addresses as sign-in callbacks of the console and portal clients (ADR-031, D-190).

A sign-in from a tenant's own address keeps its callback there (ADR-031 §4), so Keycloak must hold
each tenant host as a redirect URI and web origin of both clients.

**D-190 (Haider, option 2): no long-running process holds a Keycloak credential.**
- **The consumer** (`organization.domain.changed`, `organization.tenant.provisioned`) only marks the
  tenant's wanted addresses as changed (`sign_in_address_states.wanted_version`), as the app role.
- **The registration job** (`run_job`, from `python -m workers.sign_in_addresses`: a Helm hook Job
  at install and upgrade, and a CronJob every 2 minutes) is the only writer to Keycloak. It logs in
  to the database as its own role, `supportx_addresses`, which holds no business-table grant: it
  reads tenant data only through definers: organization's `organization_sign_in_hosts()` and
  identity's `sign_in_job_state()` and `sign_in_record(...)` (migration 0213), plus its own run
  table. It:
  1. holds an advisory lock (one writer, lane C);
  2. skips Keycloak when nothing is pending and the last full check is under an hour old;
  3. refuses to write a client whose shipped settings changed (`drifted_keys`: the baseline is
     what the realm Job ships and resets, never read back from the client), and audits the drift;
  4. validates every value it would add, and refuses the run on any bad one;
  5. registers additions before writing, re-reads, and writes only if nothing but `redirectUris`
     and `webOrigins` differs from what it checked (D-190 condition b);
  6. removes only entries it registered itself, and none when a tenant couldn't be read;
  7. audits every run in the platform chain (ADR-054, D-190 condition c); each tenant whose
     addresses changed gets its own audit entry from the worker, off the definer's event.
- Each tenant's state (`pending`, `registered`, `failed`, `refused`, `drift`) is on the admin domain
  screen and the Security overview, live through `identity_access.sign_in_addresses.changed` (the
  tenant channel's `identity.sign_in_addresses_changed`). After `FAILING_AFTER` consecutive failed
  runs the event says `failing` (D-190 condition 3).
"""

import json
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import SESSION_TENANT_KEY, Database
from app.core.logging import get_logger
from app.core.tenancy import TenantContext
from app.modules.audit import (
    SIGN_IN_ADDRESSES_RUN,
    SIGN_IN_CLIENT_DRIFT,
    WORKER,
    append_platform,
    record,
)
from app.modules.identity_access.domain import client_addresses as rules
from app.modules.identity_access.domain.client_addresses import Addresses, ClientBase
from app.modules.identity_access.events import SignInAddressesChanged
from app.modules.identity_access.infra.keycloak_addresses import KeycloakClientRepresentations
from app.modules.identity_access.infra.models import SignInAddressRun, SignInAddressState
from app.shared.events import ConsumerSpec, EventEnvelope, record_event
from app.shared.ids import new_id
from app.shared.tenants import Keep, each_tenant

log = get_logger(__name__)

ACTION = "identity.client_addresses_changed"
OBJECT_TYPE = "sign_in_client"
DOMAIN_CHANGED = "organization.domain.changed"
TENANT_PROVISIONED = "organization.tenant.provisioned"
ADDRESSES_CHANGED = SignInAddressesChanged.event_type
FULL_CHECK_EVERY = timedelta(hours=1)
_LOCK_KEY = "sign_in_address_job"
KIND_REDIRECT, KIND_ORIGIN = "redirect_uri", "web_origin"
MODES = frozenset({"deploy", "cron"})


class ClientRepresentations(Protocol):
    """Reads and replaces one OIDC client's full representation (the job's only Keycloak use)."""

    async def read(self, client_id: str) -> dict[str, Any]: ...  # noqa: D102 - Keycloak's JSON

    async def write(self, representation: dict[str, Any]) -> None: ...  # noqa: D102


def clients(settings: Settings) -> tuple[ClientBase, ...]:
    """The console and portal clients, each with the base URL its callbacks derive from."""
    return (
        ClientBase(settings.oidc_console_client_id, settings.console_url),
        ClientBase(settings.oidc_portal_client_id, settings.portal_url),
    )


def _tenant(session: AsyncSession) -> uuid.UUID:
    return uuid.UUID(str(session.info[SESSION_TENANT_KEY].tenant_id))


# --- the consumers (the worker, as the app role) -------------------------------------------------


async def mark_wanted(session: AsyncSession) -> None:
    """The session's tenant's addresses may have changed: the next job run registers them."""
    tenant = _tenant(session)
    await session.execute(
        insert(SignInAddressState)
        .values(tenant_id=tenant, wanted_version=1, outcome=rules.STATE_PENDING)
        .on_conflict_do_update(
            index_elements=[SignInAddressState.tenant_id],
            set_={
                "wanted_version": SignInAddressState.wanted_version + 1,
                "outcome": rules.STATE_PENDING,
                "updated_at": func.now(),
                "version": SignInAddressState.version + 1,
            },
        )
    )
    await record_event(
        session,
        SignInAddressesChanged(tenant_id=tenant, state=rules.STATE_PENDING, failing=False),
        aggregate_id=tenant,
    )


async def on_address_event(envelope: EventEnvelope, session: AsyncSession | None) -> None:
    """Consumer: a tenant's address set may have changed (no Keycloak call here, D-190)."""
    assert session is not None  # noqa: S101 - transactional consumer
    if envelope.event_type == DOMAIN_CHANGED:
        change = envelope.payload.get("change")
        if change not in {"verified", "removed", "failed"}:
            return  # added (pending) or a certificate: no address changes
    await mark_wanted(session)


CLIENT_ADDRESSES = ConsumerSpec(
    name="identity_access__client_addresses",
    when_read_only=Keep("D-201: security and audit keep running"),
    event_types=(DOMAIN_CHANGED, TENANT_PROVISIONED),
    handler=on_address_event,
)


async def on_addresses_changed(envelope: EventEnvelope, session: AsyncSession | None) -> None:
    """Consumer: the job's result for one tenant; its own audit entry when entries changed."""
    assert session is not None  # noqa: S101 - transactional consumer
    added = [str(e) for e in envelope.payload.get("added") or []]
    removed = [str(e) for e in envelope.payload.get("removed") or []]
    if added or removed:
        await record(
            session,
            action_code=ACTION,
            facts=WORKER,
            object_type=OBJECT_TYPE,
            details={"added": sorted(added), "removed": sorted(removed)},
        )


ADDRESSES_AUDIT = ConsumerSpec(
    name="identity_access__sign_in_addresses_audit",
    event_types=(ADDRESSES_CHANGED,),
    handler=on_addresses_changed,
    when_read_only=Keep("D-201: security and audit keep running"),
)


async def state_of(session: AsyncSession) -> SignInAddressState | None:
    """The session's tenant's registration state (the admin domain screen)."""
    found: SignInAddressState | None = await session.get(SignInAddressState, _tenant(session))
    return found


# --- the job's health (WP-014b: the consumer worker's gauges, as the app role) -------------------

HEALTH_PURPOSE = "identity_access__sign_in_address_health"
_KEEP_HEALTH = Keep("D-201: security and audit keep running")


@dataclass(frozen=True)
class JobHealth:
    """A count only, never a tenant ID, host or address (the gauge's whole input)."""

    failing_tenants: int


async def job_health(database: Database) -> JobHealth:
    """How the short job is doing, read without its credential (D-190: it is never scraped).

    `failing_tenants`: tenants whose state has `FAILING_AFTER` or more consecutive failed runs,
    the same rule as the `failing` flag of the definer's event; read tenant by tenant under RLS
    (`app.tenant_id` set), only counted. Failed Job runs are not read here (the run table belongs
    to the job's role alone): they come from Kubernetes' own Job status (kube-state-metrics,
    WP-014b A5) in the monitoring chart.
    """
    failing = 0
    async for tenant in each_tenant(database, purpose=HEALTH_PURPOSE, when_read_only=_KEEP_HEALTH):
        async with database.tenant_session(TenantContext(tenant)) as session:
            failures = await session.scalar(
                select(SignInAddressState.failures).where(SignInAddressState.tenant_id == tenant)
            )
        if failures is not None and failures >= rules.FAILING_AFTER:
            failing += 1
    return JobHealth(failing_tenants=failing)


# --- the job (as supportx_addresses: definers and its run table only) ----------------------------


@dataclass(eq=False)
class _Tenant:
    tenant_id: uuid.UUID
    hosts: frozenset[str]
    wanted_version: int
    applied_version: int
    registered: dict[str, set[str]] = field(default_factory=dict)  # client ID -> entries


@dataclass
class RunResult:
    """What one run did: its outcome code and counts (also its run record's details)."""

    outcome: str
    details: dict[str, Any] = field(default_factory=dict)  # Any: JSON for the run record


class _Refused(Exception):
    def __init__(self, outcome: str, reason: str, **details: Any) -> None:  # noqa: ANN401 - JSON
        super().__init__(reason)
        self.outcome = outcome
        self.details: dict[str, Any] = {"reason": reason, **details}


async def _read_tenants(database: Database, settings: Settings) -> tuple[list[_Tenant], bool]:
    """Every tenant's wanted hosts (organization's definer) and the job's state (identity's)."""
    async with database.platform_session() as session:
        hosts = (
            (await session.execute(text("SELECT * FROM organization_sign_in_hosts()")))
            .mappings()
            .all()
        )
        states = {
            row["tenant_id"]: row
            for row in (await session.execute(text("SELECT * FROM sign_in_job_state()")))
            .mappings()
            .all()
        }
    tenants: list[_Tenant] = []
    complete = True
    for row in hosts:
        state = states.get(row["tenant_id"])
        if row["slug"] is None or state is None:  # unreadable: remove nothing this run
            complete = False
            continue
        registered = {
            str(cid): {str(e) for e in entries}
            for cid, entries in dict(state["registered"] or {}).items()
        }
        tenants.append(
            _Tenant(
                row["tenant_id"],
                rules.tenant_hosts(
                    str(row["slug"]), settings.tenant_base_domain, list(row["verified_hosts"] or [])
                ),
                int(state["wanted_version"]),
                int(state["applied_version"]),
                registered,
            )
        )
    return tenants, complete


async def _last_full_check(database: Database) -> SignInAddressRun | None:
    async with database.platform_session() as session:
        found: SignInAddressRun | None = await session.scalar(
            select(SignInAddressRun)
            .where(SignInAddressRun.details["full"].astext == "true")
            .order_by(SignInAddressRun.created_at.desc())
            .limit(1)
        )
        return found


def _entries(addresses: Addresses) -> set[str]:
    return set(addresses.redirect_uris | addresses.web_origins)


@dataclass
class _Plan:
    client: ClientBase
    checked: dict[str, Any]  # the representation everything was checked against (Keycloak JSON)
    target: Addresses
    added: frozenset[str]
    removed: frozenset[str]


def plan_client(  # noqa: PLR0913 - the client, what it holds, and who wants what
    client: ClientBase,
    representation: dict[str, Any],
    wanted_hosts: Iterable[str],
    registered: set[str],
    *,
    complete: bool,
    allow_http: bool,
) -> _Plan:
    """What one client becomes: every wanted entry added, only our own unwanted ones removed."""
    current = rules.addresses_of(representation)
    want = rules.wanted(client, wanted_hosts)
    added = _entries(want) - _entries(current)
    bad = [e for e in added if not rules.valid_entry(client, e, allow_http=allow_http)]
    if bad:
        raise _Refused(
            rules.RUN_REFUSED,
            rules.REASON_INVALID_VALUE,
            client_id=client.client_id,
            count=len(bad),
        )
    # Only what this job registered, is no longer wanted, and is still there (lane C note 2).
    removed = (
        {e for e in registered if e not in _entries(want) and e in _entries(current)}
        if complete
        else set()
    )
    target = Addresses(
        redirect_uris=frozenset((current.redirect_uris | want.redirect_uris) - removed),
        web_origins=frozenset((current.web_origins | want.web_origins) - removed),
    )
    return _Plan(client, representation, target, frozenset(added), frozenset(removed))


def check_shipped(client_id: str, representation: Mapping[str, Any]) -> None:
    """Refuse a client whose shipped settings changed (lane C: the realm Job's own baseline)."""
    drifted = rules.drifted_keys(representation)
    if drifted:
        raise _Refused(rules.RUN_DRIFT, rules.REASON_DRIFT, client_id=client_id, keys=drifted)


class _WriteNotTaken(Exception):
    """Keycloak answered the PUT, but the address lists didn't change.

    #655 run 4: Keycloak can accept a PUT and leave a value as it was. A code only, never a value.
    """

    code = "keycloak_write_not_taken"  # -> keycloak_invalid_answer (failure_reason)


async def write_client(admin: ClientRepresentations, plan: _Plan) -> None:
    """Re-read, check nothing else moved, then replace only the two lists (D-190 condition b)."""
    fresh = await admin.read(plan.client.client_id)
    check_shipped(plan.client.client_id, fresh)
    new = rules.with_addresses(fresh, plan.target)
    # Against what was checked, not just the fresh copy: a key changed between the two reads
    # (a tampered `publicClient`, say) refuses the write rather than being PUT back.
    changed = rules.other_keys_changed(plan.checked, new)
    if changed:
        raise _Refused(
            rules.RUN_REFUSED,
            rules.REASON_REFUSED_CHANGE,
            client_id=plan.client.client_id,
            keys=changed,
        )
    await admin.write(new)
    # Read back: the PUT carries both lists in full (never a null), and they must have taken.
    if rules.addresses_of(await admin.read(plan.client.client_id)) != plan.target:
        raise _WriteNotTaken


def _owner(client: ClientBase, entry: str, wanted_by: Mapping[str, uuid.UUID]) -> uuid.UUID | None:
    host = rules.managed_host(client, entry)
    return wanted_by.get(host) if host is not None else None


def _owned(
    plans: Iterable[_Plan], wanted_by: Mapping[str, uuid.UUID]
) -> dict[uuid.UUID, list[dict[str, str]]]:
    """Each tenant's additions, as the recording definer takes them."""
    out: dict[uuid.UUID, list[dict[str, str]]] = {}
    for plan in plans:
        for entry in sorted(plan.added):
            owner = _owner(plan.client, entry, wanted_by)
            if owner is not None:
                out.setdefault(owner, []).append(
                    {
                        "client_id": plan.client.client_id,
                        "kind": KIND_REDIRECT if entry.endswith(rules.CALLBACK_PATH)
                        else KIND_ORIGIN,
                        "entry": entry,
                        "host": rules.managed_host(plan.client, entry) or "",
                    }
                )  # fmt: skip
    return out


async def _definer_record(  # noqa: PLR0913, PLR0917 - one call of the recording definer
    database: Database,
    phase: str,
    tenant: _Tenant,
    state: rules.State,
    added: list[dict[str, str]],
    removed: list[dict[str, str]],
    base_domain: str | None,
) -> None:
    async with database.platform_session() as session:
        await session.execute(
            text(
                "SELECT sign_in_record(:phase, :tenant, :state, :wanted,"
                " CAST(:added AS jsonb), CAST(:removed AS jsonb), :event, :base)"
            ),
            {
                "phase": phase,
                "tenant": tenant.tenant_id,
                "state": state,
                "wanted": tenant.wanted_version,
                "added": json.dumps(added),
                "removed": json.dumps(removed),
                "event": new_id(),
                # The definer accepts only this tenant's own hosts (lane C, #655).
                "base": base_domain,
            },
        )


async def _preregister(
    database: Database,
    tenants: Mapping[uuid.UUID, _Tenant],
    plans: list[_Plan],
    wanted_by: Mapping[str, uuid.UUID],
    base_domain: str | None,
) -> None:
    """Record every entry about to be added, per owning tenant, before any write.

    An entry recorded here but never written is harmless: removal only touches entries that are
    both registered and present on the client.
    """
    for owner, entries in _owned(plans, wanted_by).items():
        await _definer_record(
            database, "register", tenants[owner], rules.STATE_PENDING, entries, [], base_domain
        )


async def _save(  # noqa: PLR0913 - the outcome, per tenant
    database: Database,
    tenants: Iterable[_Tenant],
    plans: list[_Plan],
    wanted_by: Mapping[str, uuid.UUID],
    state: rules.State,
    *,
    base_domain: str | None = None,
) -> None:
    """Each tenant's result, through the recording definer (its state, removals and event)."""
    ok = state == rules.STATE_REGISTERED
    owned = _owned(plans, wanted_by) if ok else {}
    for tenant in tenants:
        removed = (
            [
                {"client_id": p.client.client_id, "entry": e}
                for p in plans
                for e in sorted(p.removed & tenant.registered.get(p.client.client_id, set()))
            ]
            if ok
            else []
        )
        await _definer_record(
            database,
            "result",
            tenant,
            state,
            owned.get(tenant.tenant_id, []),
            removed,
            base_domain,
        )


async def _record_run(database: Database, mode: str, result: RunResult, started: datetime) -> None:
    """The run's operational record (its table) and its audit (the platform chain, ADR-054)."""
    async with database.platform_session() as session:
        session.add(
            SignInAddressRun(
                id=new_id(),
                mode=mode,
                outcome=result.outcome,
                details=result.details,
                started_at=started,
            )
        )
        audited = {
            k: v
            for k, v in {"mode": mode, "outcome": result.outcome, **result.details}.items()
            if k in {"mode", "outcome", "reason", "tenants", "added", "removed", "complete", "full"}
        }
        await append_platform(session, SIGN_IN_ADDRESSES_RUN, audited)
        if result.outcome == rules.RUN_DRIFT and "client_id" in result.details:
            await append_platform(
                session,
                SIGN_IN_CLIENT_DRIFT,
                {
                    "source": "address_job",
                    "client_id": str(result.details["client_id"]),
                    "keys": list(result.details.get("keys", [])),
                },
            )
    log.info("sign_in_addresses_run", mode=mode, outcome=result.outcome)


async def run_job(
    database: Database,
    settings: Settings,
    admin: ClientRepresentations | None,
    *,
    mode: str,
    now: datetime | None = None,
) -> RunResult:
    """One registration run (`mode`: `deploy` at install and upgrade, `cron` every 2 minutes)."""
    if mode not in MODES:
        msg = f"unknown mode {mode!r}"
        raise ValueError(msg)
    started = now or datetime.now(UTC)
    async with database.platform_session() as lock:
        got = await lock.scalar(
            select(func.pg_try_advisory_xact_lock(func.hashtextextended(_LOCK_KEY, 0)))
        )
        if got:
            result = await _run_locked(database, settings, admin, mode=mode, started=started)
        else:  # another run is writing: this one changes nothing
            result = RunResult(
                rules.RUN_UNCHANGED, {"reason": rules.REASON_ANOTHER_RUN, "full": False}
            )
    await _record_run(database, mode, result, started)
    return result


async def _run_locked(
    database: Database,
    settings: Settings,
    admin: ClientRepresentations | None,
    *,
    mode: str,
    started: datetime,
) -> RunResult:
    tenants, complete = await _read_tenants(database, settings)
    pending = [t for t in tenants if t.wanted_version > t.applied_version]
    last_full = await _last_full_check(database)
    full = (
        mode == "deploy" or last_full is None or started - last_full.created_at >= FULL_CHECK_EVERY
    )
    if not pending and not full:
        return RunResult(rules.RUN_UNCHANGED, {"tenants": len(tenants), "full": False})
    wanted_by: dict[str, uuid.UUID] = {}
    registered: dict[str, set[str]] = {}
    for tenant in tenants:
        for host in sorted(tenant.hosts):
            wanted_by.setdefault(host, tenant.tenant_id)
        for cid, entries in tenant.registered.items():
            registered.setdefault(cid, set()).update(entries)
    if admin is None:  # no key mounted: say so on every waiting tenant's screen
        await _save(database, pending, [], wanted_by, rules.STATE_FAILED)
        return RunResult(rules.RUN_FAILED, {"reason": rules.REASON_NOT_CONFIGURED, "full": False})
    by_id = {t.tenant_id: t for t in tenants}
    try:
        plans = await _apply(admin, settings, wanted_by, registered, complete, database, by_id)
    except _Refused as refused:
        state = rules.STATE_DRIFT if refused.outcome == rules.RUN_DRIFT else rules.STATE_REFUSED
        await _save(database, pending, [], wanted_by, state)
        log.warning("sign_in_addresses_refused", **refused.details)  # codes and key names only
        return RunResult(refused.outcome, {**refused.details, "full": False})
    except Exception as error:  # noqa: BLE001 - Keycloak down, a timeout: recorded, tried again
        code = rules.failure_reason(
            getattr(error, "code", None), database=isinstance(error, SQLAlchemyError)
        )
        await _save(database, pending, [], wanted_by, rules.STATE_FAILED)
        log.warning("sign_in_addresses_failed", code=code)  # never the error text (it may echo)
        return RunResult(rules.RUN_FAILED, {"reason": code, "full": False})
    changed = [p for p in plans if p.added or p.removed]
    touched = {o for p in changed for e in p.added if (o := _owner(p.client, e, wanted_by))}
    touched |= {
        t.tenant_id
        for t in tenants
        for p in changed
        if p.removed & t.registered.get(p.client.client_id, set())
    }
    saved = [t for t in tenants if t.wanted_version > t.applied_version or t.tenant_id in touched]
    await _save(
        database,
        saved,
        plans,
        wanted_by,
        rules.STATE_REGISTERED,
        base_domain=settings.tenant_base_domain,
    )
    return RunResult(
        rules.RUN_APPLIED if changed else rules.RUN_UNCHANGED,
        {
            "full": True,
            "tenants": len(tenants),
            "complete": complete,
            "added": sum(len(p.added) for p in plans),
            "removed": sum(len(p.removed) for p in plans),
        },
    )


async def _apply(  # noqa: PLR0913, PLR0917 - the run's inputs, explicit
    admin: ClientRepresentations,
    settings: Settings,
    wanted_by: Mapping[str, uuid.UUID],
    registered: Mapping[str, set[str]],
    complete: bool,  # noqa: FBT001 - positional by its one caller
    database: Database,
    tenants: Mapping[uuid.UUID, _Tenant],
) -> list[_Plan]:
    """Read, check the shipped settings, validate, pre-register, then write each changed client."""
    reps = {c.client_id: await admin.read(c.client_id) for c in clients(settings)}
    # The same baseline on every install (D-200): never the dev quick-sign-in client, never
    # a password grant on the console or portal.
    for client_id, rep in reps.items():
        check_shipped(client_id, rep)
    plans = [
        plan_client(
            client,
            reps[client.client_id],
            wanted_by,
            set(registered.get(client.client_id, set())),
            complete=complete,
            allow_http=settings.profile == "dev",
        )
        for client in clients(settings)
    ]
    await _preregister(database, tenants, plans, wanted_by, settings.tenant_base_domain)
    for plan in plans:
        if plan.added or plan.removed:
            await write_client(admin, plan)
    return plans


async def run_with_key_file(
    database: Database, settings: Settings, key_file: str | None, *, mode: str
) -> RunResult:
    """The job's entry: the Keycloak client from the mounted private key (none: not set up)."""
    admin = KeycloakClientRepresentations.from_settings(settings, key_file)
    try:
        return await run_job(database, settings, admin, mode=mode)
    finally:
        if admin is not None:
            await admin.close()


__all__ = [
    "ADDRESSES_AUDIT",
    "CLIENT_ADDRESSES",
    "MODES",
    "ClientRepresentations",
    "RunResult",
    "check_shipped",
    "clients",
    "mark_wanted",
    "on_address_event",
    "on_addresses_changed",
    "plan_client",
    "run_job",
    "run_with_key_file",
    "state_of",
    "write_client",
]
