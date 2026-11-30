"""Tenant addresses as sign-in callbacks of the console and portal clients (ADR-031, D-190).

A sign-in from a tenant's own address keeps its callback there (ADR-031 §4), so Keycloak must hold
each tenant host as a redirect URI and web origin of both clients.

**D-190 (Haider, option 2): no long-running process holds a Keycloak credential.**
- **The consumer** (`organization.domain.changed`, `organization.tenant.provisioned`) only marks the
  tenant's wanted addresses as changed (`sign_in_address_states.wanted_version`). It never calls
  Keycloak: the consumers worker has no Keycloak secret for this.
- **The registration job** (`run_job`, from `python -m workers.sign_in_addresses`: a Helm hook Job
  at install and upgrade, and a CronJob every 2 minutes) is the only writer. Its secret is mounted
  only into its own pod. It:
  1. holds an advisory lock (one writer, lane C);
  2. reads every tenant's wanted hosts under RLS, one tenant at a time;
  3. skips Keycloak when nothing is pending and the last full check is under an hour old;
  4. checks each client's settings fingerprint against the last deploy run's, and refuses to write
     on drift (lane C: never PUT back a tampered client);
  5. validates every value it would add (`valid_entry`), and refuses the run on any bad one;
  6. re-reads the client just before writing and refuses unless the new representation differs
     from the one it checked **only** in `redirectUris` and `webOrigins` (D-190 condition b);
  7. removes only entries it registered itself (`sign_in_address_registrations`), and nothing at all
     when a tenant couldn't be read;
  8. writes one run record (D-190 condition c: `sign_in_address_runs`), and audits each tenant whose
     addresses changed (`identity.client_addresses_changed`).
- Each tenant's state (`pending`, `registered`, `failed`, `refused`, `drift`) is shown on the admin
  domain screen, live through `identity_access.sign_in_addresses.changed` (the tenant channel's
  `identity.sign_in_addresses_changed`). After `FAILING_AFTER`
  consecutive failures the event says `failing` (D-190 condition 3).
"""

import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import SESSION_TENANT_KEY, Database
from app.core.logging import get_logger
from app.core.tenancy import TenantContext
from app.modules.audit import WORKER, record
from app.modules.identity_access.domain import client_addresses as rules
from app.modules.identity_access.domain.client_addresses import Addresses, ClientBase
from app.modules.identity_access.events import SignInAddressesChanged
from app.modules.identity_access.infra.keycloak_addresses import KeycloakClientRepresentations
from app.modules.identity_access.infra.models import (
    SignInAddressRegistration,
    SignInAddressRun,
    SignInAddressState,
)
from app.modules.organization import tenant_addresses
from app.shared.events import ConsumerSpec, EventEnvelope, record_event

log = get_logger(__name__)

ACTION = "identity.client_addresses_changed"
OBJECT_TYPE = "sign_in_client"
DOMAIN_CHANGED = "organization.domain.changed"
TENANT_PROVISIONED = "organization.tenant.provisioned"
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


# --- the consumer: mark the tenant pending -----------------------------------------------------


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
    event_types=(DOMAIN_CHANGED, TENANT_PROVISIONED),
    handler=on_address_event,
)


async def state_of(session: AsyncSession) -> SignInAddressState | None:
    """The session's tenant's registration state (the admin domain screen)."""
    found: SignInAddressState | None = await session.get(SignInAddressState, _tenant(session))
    return found


# --- the job ------------------------------------------------------------------------------------


@dataclass(eq=False)
class _Tenant:
    tenant_id: uuid.UUID
    hosts: frozenset[str]
    wanted_version: int
    applied_version: int
    failures: int
    registered: dict[str, set[str]] = field(default_factory=dict)  # client ID -> entries


@dataclass
class RunResult:
    """What one run did: its outcome code and counts (also its record's details)."""

    outcome: str
    details: dict[str, Any] = field(default_factory=dict)  # Any: JSON for the run record


class _Refused(Exception):
    def __init__(self, outcome: str, reason: str, **details: Any) -> None:  # noqa: ANN401 - JSON
        super().__init__(reason)
        self.outcome = outcome
        self.details: dict[str, Any] = {"reason": reason, **details}


async def _tenant_ids(database: Database) -> list[uuid.UUID]:
    async with database.platform_session() as session:
        return list((await session.scalars(text("SELECT audit_tenant_ids()"))).all())


async def _read_tenants(database: Database, settings: Settings) -> tuple[list[_Tenant], bool]:
    """Every tenant's wanted hosts, state and registrations; False if any tenant failed to read."""
    found: list[_Tenant] = []
    complete = True
    for tenant in await _tenant_ids(database):
        try:
            async with database.tenant_session(TenantContext(tenant)) as session:
                mine = await tenant_addresses(session)
                state = await session.get(SignInAddressState, tenant)
                rows = await session.scalars(
                    select(SignInAddressRegistration).where(
                        SignInAddressRegistration.deleted_at.is_(None)
                    )
                )
                registered: dict[str, set[str]] = {}
                for row in rows:
                    registered.setdefault(row.client_id, set()).add(row.entry)
        except Exception:  # one tenant's failure never stops the others; it is logged
            log.exception("sign_in_addresses_tenant_unreadable", tenant_id=str(tenant))
            complete = False
            continue
        hosts = rules.tenant_hosts(mine.slug, settings.tenant_base_domain, mine.verified_hosts)
        found.append(
            _Tenant(
                tenant,
                hosts,
                state.wanted_version if state else 1,
                state.applied_version if state else 0,
                state.failures if state else 0,
                registered,
            )
        )
    return found, complete


async def _last_run(database: Database, *, deploy: bool) -> SignInAddressRun | None:
    """The last deploy run (its fingerprints), or the last full check (deploy or cron)."""
    async with database.platform_session() as session:
        query = select(SignInAddressRun).order_by(SignInAddressRun.created_at.desc()).limit(1)
        if deploy:  # the last deploy run that recorded a baseline (a failed one has none)
            query = query.where(
                SignInAddressRun.mode == "deploy", SignInAddressRun.details.has_key("fingerprints")
            )
        else:
            query = query.where(SignInAddressRun.details["full"].astext == "true")
        found: SignInAddressRun | None = await session.scalar(query)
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
            rules.RUN_REFUSED, "invalid_value", client_id=client.client_id, count=len(bad)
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


async def write_client(admin: ClientRepresentations, plan: _Plan, baseline: str | None) -> None:
    """Re-read, check nothing else moved, then replace only the two lists (D-190 condition b)."""
    fresh = await admin.read(plan.client.client_id)
    if baseline is not None and rules.fingerprint(fresh) != baseline:
        raise _Refused(rules.RUN_DRIFT, "settings_changed", client_id=plan.client.client_id)
    new = rules.with_addresses(fresh, plan.target)
    # Against what was checked, not just the fresh copy: a key changed between the two reads
    # (a tampered `publicClient`, say) refuses the write rather than being PUT back.
    changed = rules.other_keys_changed(plan.checked, new)
    if changed:
        raise _Refused(
            rules.RUN_REFUSED, "other_keys_changed", client_id=plan.client.client_id, keys=changed
        )
    await admin.write(new)


def _owner(client: ClientBase, entry: str, wanted_by: Mapping[str, uuid.UUID]) -> uuid.UUID | None:
    host = rules.managed_host(client, entry)
    return wanted_by.get(host) if host is not None else None


async def _register(
    session: AsyncSession,
    tenant: _Tenant,
    plans: list[_Plan],
    wanted_by: Mapping[str, uuid.UUID],
    now: datetime,
) -> dict[str, dict[str, list[str]]]:
    """The tenant's registrations after a write; what changed, for its audit entry."""
    changes: dict[str, dict[str, list[str]]] = {}
    for plan in plans:
        cid = plan.client.client_id
        mine_added = sorted(
            e for e in plan.added if _owner(plan.client, e, wanted_by) == tenant.tenant_id
        )
        # Additions were registered before the write (`_preregister`), so a run that stops part
        # way never leaves an entry in Keycloak that SupportX doesn't know it added.
        mine_removed = sorted(plan.removed & tenant.registered.get(cid, set()))
        if mine_removed:
            for row in await session.scalars(
                select(SignInAddressRegistration).where(
                    SignInAddressRegistration.client_id == cid,
                    SignInAddressRegistration.entry.in_(mine_removed),
                    SignInAddressRegistration.deleted_at.is_(None),
                )
            ):
                row.deleted_at = now
        if mine_added or mine_removed:
            changes[cid] = {"added": mine_added, "removed": mine_removed}
    return changes


async def _preregister(
    database: Database, plans: list[_Plan], wanted_by: Mapping[str, uuid.UUID]
) -> None:
    """Record every entry about to be added, per owning tenant, before any write.

    An entry recorded here but never written is harmless: removal only touches entries that are
    both registered and present on the client.
    """
    by_tenant: dict[uuid.UUID, list[tuple[_Plan, str]]] = {}
    for plan in plans:
        for entry in sorted(plan.added):
            if (owner := _owner(plan.client, entry, wanted_by)) is not None:
                by_tenant.setdefault(owner, []).append((plan, entry))
    for tenant, entries in by_tenant.items():
        async with database.tenant_session(TenantContext(tenant)) as session:
            for plan, entry in entries:
                await session.execute(
                    insert(SignInAddressRegistration)
                    .values(
                        id=uuid.uuid4(),
                        tenant_id=tenant,
                        client_id=plan.client.client_id,
                        kind=KIND_REDIRECT if entry.endswith(rules.CALLBACK_PATH) else KIND_ORIGIN,
                        entry=entry,
                        host=rules.managed_host(plan.client, entry) or "",
                    )
                    .on_conflict_do_nothing(
                        index_elements=["tenant_id", "client_id", "entry"],
                        index_where=SignInAddressRegistration.deleted_at.is_(None),
                    )
                )


async def _save(  # noqa: PLR0913, PLR0917 - the outcome, per tenant
    database: Database,
    tenants: Iterable[_Tenant],
    plans: list[_Plan],
    wanted_by: Mapping[str, uuid.UUID],
    state: rules.State,
    now: datetime,
) -> None:
    """Each tenant's registrations, state, audit and live event, in its own transaction."""
    ok = state == rules.STATE_REGISTERED
    for tenant in tenants:
        async with database.tenant_session(TenantContext(tenant.tenant_id)) as session:
            changes = await _register(session, tenant, plans, wanted_by, now) if ok else {}
            failures = 0 if ok else tenant.failures + 1
            values: dict[str, Any] = {"outcome": state, "failures": failures, "last_run_at": now}
            if ok:
                values["applied_version"] = tenant.wanted_version
            await session.execute(
                insert(SignInAddressState)
                .values(tenant_id=tenant.tenant_id, wanted_version=tenant.wanted_version, **values)
                .on_conflict_do_update(
                    index_elements=[SignInAddressState.tenant_id],
                    set_={
                        **values,
                        "updated_at": func.now(),
                        "version": SignInAddressState.version + 1,
                    },
                )
            )
            if changes:
                await record(
                    session,
                    action_code=ACTION,
                    facts=WORKER,
                    object_type=OBJECT_TYPE,
                    details=changes,
                )
            await record_event(
                session,
                SignInAddressesChanged(
                    tenant_id=tenant.tenant_id,
                    state=state,
                    failing=not ok and failures >= rules.FAILING_AFTER,
                ),
                aggregate_id=tenant.tenant_id,
            )


async def _record_run(database: Database, mode: str, result: RunResult, started: datetime) -> None:
    """D-190 condition c: one record per run, whatever happened (codes, counts, hosts only)."""
    async with database.platform_session() as session:
        session.add(
            SignInAddressRun(
                id=uuid.uuid4(),
                mode=mode,
                outcome=result.outcome,
                details=result.details,
                started_at=started,
            )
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
            result = RunResult(rules.RUN_UNCHANGED, {"reason": "another_run", "full": False})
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
    last_full = await _last_run(database, deploy=False)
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
    if admin is None:  # no secret mounted: say so on every waiting tenant's screen
        await _save(database, pending, [], wanted_by, rules.STATE_FAILED, started)
        return RunResult(rules.RUN_FAILED, {"reason": "not_configured", "full": False})
    try:
        plans, prints = await _apply(
            admin, settings, mode, wanted_by, registered, complete=complete, database=database
        )
    except _Refused as refused:
        state = rules.STATE_DRIFT if refused.outcome == rules.RUN_DRIFT else rules.STATE_REFUSED
        await _save(database, pending, [], wanted_by, state, started)
        log.warning("sign_in_addresses_refused", **refused.details)  # codes and IDs only
        return RunResult(refused.outcome, {**refused.details, "full": False})
    except Exception as error:  # noqa: BLE001 - Keycloak down, a timeout: recorded, tried again
        code = str(getattr(error, "code", type(error).__name__))
        await _save(database, pending, [], wanted_by, rules.STATE_FAILED, started)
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
    await _save(database, saved, plans, wanted_by, rules.STATE_REGISTERED, started)
    details: dict[str, Any] = {
        "full": True,
        "tenants": len(tenants),
        "complete": complete,
        "added": sum(len(p.added) for p in plans),
        "removed": sum(len(p.removed) for p in plans),
    }
    if mode == "deploy":
        details["fingerprints"] = prints
    return RunResult(rules.RUN_APPLIED if changed else rules.RUN_UNCHANGED, details)


async def _apply(  # noqa: PLR0913 - the run's inputs, explicit
    admin: ClientRepresentations,
    settings: Settings,
    mode: str,
    wanted_by: Mapping[str, uuid.UUID],
    registered: Mapping[str, set[str]],
    *,
    complete: bool,
    database: Database,
) -> tuple[list[_Plan], dict[str, str]]:
    """Read, check against the deploy baseline, validate, then write each changed client."""
    reps = {c.client_id: await admin.read(c.client_id) for c in clients(settings)}
    prints = {cid: rules.fingerprint(rep) for cid, rep in reps.items()}
    if mode == "deploy":
        # The deploy run sets the baseline: it runs after the realm Job restored the shipped
        # client settings, so what it sees is what later runs expect (see the PR's open point).
        baselines = prints
    else:
        last = await _last_run(database, deploy=True)
        baselines = dict((last.details or {}).get("fingerprints", {})) if last else {}
        moved = sorted(cid for cid, fp in prints.items() if baselines.get(cid) != fp)
        if moved:
            raise _Refused(rules.RUN_DRIFT, "settings_changed", clients=moved)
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
    await _preregister(database, plans, wanted_by)
    for plan in plans:
        if plan.added or plan.removed:
            await write_client(admin, plan, baselines.get(plan.client.client_id))
    return plans, prints


async def run_with_secret_file(
    database: Database, settings: Settings, secret_file: str | None, *, mode: str
) -> RunResult:
    """The job's entry: the Keycloak client from the mounted secret file (none: not configured)."""
    admin = KeycloakClientRepresentations.from_settings(settings, secret_file)
    try:
        return await run_job(database, settings, admin, mode=mode)
    finally:
        if admin is not None:
            await admin.close()


__all__ = [
    "CLIENT_ADDRESSES",
    "MODES",
    "ClientRepresentations",
    "RunResult",
    "clients",
    "mark_wanted",
    "on_address_event",
    "plan_client",
    "run_job",
    "run_with_secret_file",
    "state_of",
    "write_client",
]
