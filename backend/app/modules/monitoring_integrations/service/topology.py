"""The MonetX topology import (WP-053 S6; REQ-CMDB-013, REQ-CMDB-014, REQ-INT-041): devices → CIs.

- Hourly per connection, or at once after "run now" (a `running` run row waits for the next
  tick of the schedule). One import per connection at a time: its row is locked SKIP LOCKED.
- Writes go through cmdb's public `monitored_*` functions, as the sync identity: a new device is
  a new CI (`origin=monetx`), a known one is updated where `monetx` wins the CMDB's source
  precedence (S4), and fields a person set and that outrank it are kept.
- A device missing from one run is `stale`; missing from 3 in a row it's `ended` and its CI moves
  to its end-of-life state. **Never deleted.**
- Links the import made are remembered (`monitoring_links`); only those are ever removed. A link
  a person drew, even between the same two CIs, is never touched.
"""

import uuid
from collections import Counter
from datetime import datetime, timedelta
from typing import Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import SESSION_TENANT_KEY, Database
from app.core.errors import NotFound
from app.core.logging import get_logger
from app.core.tenancy import TenantContext
from app.modules import cmdb, licensing
from app.modules.monitoring_integrations.domain.monitoring import (
    DeviceState,
    RunState,
    after_run,
    ci_type_for,
    relationship_type_for,
    site_for,
)
from app.modules.monitoring_integrations.events import DeviceSeenChanged, TopologyRunChanged
from app.modules.monitoring_integrations.infra.models import (
    MonitoredDevice,
    MonitoredLink,
    MonitoringConnection,
    TopologyRun,
)
from app.modules.monitoring_integrations.infra.monetx_client import (
    Device,
    Link,
    MonitoringUnavailableError,
)
from app.modules.monitoring_integrations.service.connections import FEATURE, client_for
from app.shared.clock import system_clock
from app.shared.events import record_event
from app.shared.history import Source
from app.shared.tenants import PausedCategory, Skip, each_tenant

log = get_logger(__name__)
EVERY = timedelta(hours=1)
SOURCE: Final[Source] = "integration"


def _tenant(session: AsyncSession) -> uuid.UUID:
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    return tenant


async def _seen_changed(session: AsyncSession, row: MonitoredDevice, before: str | None) -> None:
    """Tell the CI's screens when its device's seen state changes (never on a new row)."""
    if before is not None and before != row.state:
        await record_event(
            session, DeviceSeenChanged(ci_id=row.ci_id, state=row.state), aggregate_id=row.ci_id
        )


async def request_run(session: AsyncSession, connection_id: uuid.UUID) -> TopologyRun:
    """Run now: a waiting run the schedule starts within a minute (one waiting at a time)."""
    await licensing.require_feature(_tenant(session), FEATURE)
    connection = await session.scalar(
        select(MonitoringConnection).where(
            MonitoringConnection.id == connection_id, MonitoringConnection.deleted_at.is_(None)
        )
    )
    if connection is None:
        raise NotFound(code="monitoring_connection_not_found")
    waiting = await session.scalar(
        select(TopologyRun).where(
            TopologyRun.connection_id == connection_id,
            TopologyRun.state == RunState.RUNNING.value,
        )
    )
    if waiting is not None:
        return waiting
    run = TopologyRun(
        tenant_id=connection.tenant_id,
        connection_id=connection_id,
        started_at=system_clock.now(),
        state=RunState.RUNNING.value,
        counts={},
    )
    session.add(run)
    await session.flush()
    await _event(session, run)
    return run


async def list_runs(
    session: AsyncSession, connection_id: uuid.UUID, *, limit: int = 20
) -> list[TopologyRun]:
    """The connection's latest runs, newest first."""
    rows = await session.scalars(
        select(TopologyRun)
        .where(TopologyRun.connection_id == connection_id)
        .order_by(TopologyRun.started_at.desc(), TopologyRun.id.desc())
        .limit(max(1, min(limit, 100)))
    )
    return list(rows)


async def _event(session: AsyncSession, run: TopologyRun) -> None:
    counts = run.counts or {}
    await record_event(
        session,
        TopologyRunChanged(
            connection_id=run.connection_id,
            run_id=run.id,
            state=run.state,
            created=int(counts.get("created", 0)),
            updated=int(counts.get("updated", 0)),
            stale=int(counts.get("stale", 0)),
            ended=int(counts.get("ended", 0)),
        ),
        aggregate_id=run.connection_id,
    )


async def _import_devices(
    session: AsyncSession, connection: MonitoringConnection, devices: list[Device]
) -> tuple[dict[str, uuid.UUID], Counter[str]]:
    """Devices to CIs; the external ID → CI of every device seen, and the counts."""
    counts: Counter[str] = Counter()
    now = system_clock.now()
    known = {
        d.external_id: d
        for d in await session.scalars(
            select(MonitoredDevice).where(MonitoredDevice.connection_id == connection.id)
        )
    }
    seen: dict[str, uuid.UUID] = {}
    for device in devices:
        site = site_for(connection.site_map or {}, device.group)
        values = {"name": device.name, "site_id": uuid.UUID(site) if site else None}
        row = known.get(device.id)
        if row is None:
            ci_id = await cmdb.monitored_ci_create(
                session,
                type_api_name=ci_type_for(device.kind, connection.device_kinds),
                values=values,
                source=SOURCE,
            )
            row = MonitoredDevice(
                tenant_id=connection.tenant_id,
                connection_id=connection.id,
                external_id=device.id,
                ci_id=ci_id,
            )
            session.add(row)
            known[device.id] = row
            counts["created"] += 1
        else:
            update = await cmdb.monitored_ci_update(session, row.ci_id, values, source=SOURCE)
            if update is not None and update.changed:
                counts["updated"] += 1
        before = row.state
        state = DeviceState(row.state or DeviceState.SEEN.value)
        after = after_run(seen=True, missed_runs=row.missed_runs or 0, state=state)
        if after.restore or row.seen_again_at is not None:
            await _device_back(session, row, counts, now, first=after.restore)
        row.state, row.missed_runs, row.last_seen_at = after.state.value, after.missed_runs, now
        await _seen_changed(session, row, before)
        row.host_group = device.group[:200] if device.group else None  # S7a's group mapping
        seen[device.id] = row.ci_id
    for external, row in known.items():
        if external in seen:
            continue
        after = after_run(
            seen=False, missed_runs=row.missed_runs or 0, state=DeviceState(row.state)
        )
        before = row.state
        row.state, row.missed_runs = after.state.value, after.missed_runs
        await _seen_changed(session, row, before)
        counts[after.state.value] += 1
        if after.retire:
            retired = await cmdb.monitored_retire(session, row.ci_id, source=SOURCE)
            row.seen_again_at = None
            if retired is not None:  # kept, so the device coming back can put it back (0252)
                row.pre_end_state_id = retired.from_state_id
                row.ended_version = retired.version
    await session.flush()
    return seen, counts


async def _import_links(
    session: AsyncSession,
    connection: MonitoringConnection,
    links: list[Link],
    seen: dict[str, uuid.UUID],
) -> Counter[str]:
    """Links between seen devices, each with the devices' rule (REQ-CMDB-014 AC1, 0252).

    A link the import made that MonetX didn't report is stale after one import and ended after
    `ENDED_AFTER` in a row (its relationship soft-deleted with its own history words); its row is
    kept, so the link coming back restores the SAME relationship, never a new one.
    """
    counts: Counter[str] = Counter()
    now = system_clock.now()
    made = {
        m.external_id: m
        for m in await session.scalars(
            select(MonitoredLink).where(MonitoredLink.connection_id == connection.id)
        )
    }
    current: set[str] = set()
    for link in links:
        a, b = seen.get(link.from_id), seen.get(link.to_id)
        if a is None or b is None or a == b:
            continue
        current.add(link.id)
        row = made.get(link.id)
        if row is not None:
            await _link_seen_again(session, row, counts)
            row.last_seen_at = now
            continue
        type_code = relationship_type_for(connection.link_kinds or {}, link.kind)
        relationship = await cmdb.monitored_link(session, a, b, type_code=type_code, source=SOURCE)
        if relationship is None:
            continue  # already there (a person drew it): never ours, so never removed
        session.add(
            MonitoredLink(
                tenant_id=connection.tenant_id,
                connection_id=connection.id,
                external_id=link.id,
                relationship_id=relationship,
                state=DeviceState.SEEN.value,
                missed_runs=0,
                last_seen_at=now,
            )
        )
        counts["linked"] += 1
    for external, row in made.items():
        if external not in current:
            await _link_missed(session, row, counts)
    await session.flush()
    return counts


async def _device_back(
    session: AsyncSession,
    row: MonitoredDevice,
    counts: Counter[str],
    now: datetime,
    *,
    first: bool,
) -> None:
    """A device MonetX reports again after the import ended its CI (the coordinator's ruling E).

    The first time back: the CI's earlier state is restored if nobody changed the state since;
    else, and on every later import while the CI stays ended, "Seen in MonetX again since" shows
    and a person decides. A CI ended before 0252 has no earlier state kept: the hint.
    """
    retired = (
        cmdb.Retired(row.pre_end_state_id, row.ended_version)
        if first and row.pre_end_state_id is not None and row.ended_version is not None
        else None
    )
    outcome = await cmdb.monitored_unretire(session, row.ci_id, retired=retired, source=SOURCE)
    row.pre_end_state_id, row.ended_version = None, None
    if outcome == cmdb.RESTORED:
        counts["restored"] += 1
        row.seen_again_at = None
    elif outcome == cmdb.CHANGED:
        row.seen_again_at = row.seen_again_at or now
    else:
        row.seen_again_at = None


async def _link_seen_again(session: AsyncSession, row: MonitoredLink, counts: Counter[str]) -> None:
    """MonetX reports a link the import made: current again, or restored when it had ended."""
    state = DeviceState(row.state or DeviceState.SEEN.value)
    after = after_run(seen=True, missed_runs=row.missed_runs or 0, state=state)
    if after.restore:
        if not await cmdb.monitored_relink(session, row.relationship_id, source=SOURCE):
            return  # drawn again by hand meanwhile (or an end is gone): it stays ended
        counts["relinked"] += 1
    elif state is DeviceState.STALE:
        await cmdb.monitored_link_seen(session, row.relationship_id, stale=False, source=SOURCE)
    row.state, row.missed_runs = after.state.value, after.missed_runs


async def _link_missed(session: AsyncSession, row: MonitoredLink, counts: Counter[str]) -> None:
    """MonetX didn't report a link the import made: stale, or ended after `ENDED_AFTER` runs."""
    state = DeviceState(row.state or DeviceState.SEEN.value)
    if state is DeviceState.ENDED:
        return  # already ended: nothing more to count
    after = after_run(seen=False, missed_runs=row.missed_runs or 0, state=state)
    if after.retire:
        await cmdb.monitored_unlink(session, row.relationship_id, source=SOURCE, ended=True)
        counts["unlinked"] += 1
    elif state is DeviceState.SEEN:
        await cmdb.monitored_link_seen(session, row.relationship_id, stale=True, source=SOURCE)
        counts["links_stale"] += 1
    row.state, row.missed_runs = after.state.value, after.missed_runs


async def run_connection(
    session: AsyncSession, settings: Settings, connection: MonitoringConnection, run: TopologyRun
) -> TopologyRun:
    """One import; the run finishes `done` with counts, or `failed` with a labelled code.

    REQ-CMDB-013 (topology import from MonetX) and REQ-CMDB-014 (what disappears is marked
    stale, then ended, never deleted) start here.
    """
    try:
        client = await client_for(session, settings, connection)
        devices = await client.devices()
        links = await client.links()
    except MonitoringUnavailableError as error:
        run.state, run.error_code = RunState.FAILED.value, error.code
        connection.last_error_code = error.code
    else:
        seen, counts = await _import_devices(session, connection, devices)
        counts.update(await _import_links(session, connection, links, seen))
        run.state, run.counts, run.error_code = RunState.DONE.value, dict(counts), None
        connection.last_error_code = None
    now = system_clock.now()
    run.finished_at = now
    connection.last_run_at = now
    await session.flush()
    await _event(session, run)
    return run


async def _due(session: AsyncSession) -> list[tuple[MonitoringConnection, TopologyRun | None]]:
    """Connections whose hour is up or with a waiting run, each locked (SKIP LOCKED)."""
    cutoff = system_clock.now() - EVERY
    connections = list(
        await session.scalars(
            select(MonitoringConnection)
            .where(
                MonitoringConnection.deleted_at.is_(None),
                MonitoringConnection.enabled.is_(True),
                MonitoringConnection.secret_ref.is_not(None),
            )
            .with_for_update(skip_locked=True)
        )
    )
    out: list[tuple[MonitoringConnection, TopologyRun | None]] = []
    for connection in connections:
        waiting = await session.scalar(
            select(TopologyRun)
            .where(
                TopologyRun.connection_id == connection.id,
                TopologyRun.state == RunState.RUNNING.value,
            )
            .limit(1)
        )
        if waiting is not None or connection.last_run_at is None or connection.last_run_at < cutoff:
            out.append((connection, waiting))
    return out


async def run_tenant(session: AsyncSession, settings: Settings) -> int:
    """Every due connection of the tenant; how many ran.

    Nothing without MonetX in the tenant's plan. A read-only tenant never gets here: the
    schedule's walk skips it (`each_tenant`, `Skip(topology_import)`; ADR-055, D-201).
    """
    if not await licensing.has_feature(_tenant(session), FEATURE):
        return 0
    ran = 0
    for connection, waiting in await _due(session):
        run = waiting
        if run is None:
            run = TopologyRun(
                tenant_id=connection.tenant_id,
                connection_id=connection.id,
                started_at=system_clock.now(),
                state=RunState.RUNNING.value,
                counts={},
            )
            session.add(run)
            await session.flush()
        await run_connection(session, settings, connection, run)
        ran += 1
    return ran


# Topology changes CI records in the background: record-changing automation, not intake, so it
# pauses while the licence is read-only and catches up on restore at its normal hourly rate
# (the coordinator's ruling, 2026-12-02; D-201).
WHEN_READ_ONLY = Skip(PausedCategory.TOPOLOGY_IMPORT)


async def topology_schedule(database: Database, settings: Settings) -> None:
    """Every minute: each writable tenant's due imports (RLS: app.tenant_id set per tenant)."""
    async for tenant in each_tenant(
        database, purpose="monitoring_integrations__topology", when_read_only=WHEN_READ_ONLY
    ):
        try:
            async with database.tenant_session(TenantContext(tenant)) as session:
                await run_tenant(session, settings)
        except Exception:  # pragma: no cover - one tenant's failure must not stop the others
            log.exception("monitoring_topology_failed", tenant_id=str(tenant))
