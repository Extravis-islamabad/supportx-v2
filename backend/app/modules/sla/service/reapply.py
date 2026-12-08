"""Re-apply a policy's new version to open records, as a background job (WP-048a S2; REQ-SLA-031).

A saved change to a policy is a new version (`sla_policies.version`); records already running
keep the version they started with (AC1: their clocks hold the targets they were given). An
admin may ask to re-apply the current version to the open records still on an older one (AC2).
The job freezes those records when asked and runs in the consumers worker in batches of BATCH,
**as the admin who asked**; each record goes through its owning module's `reapply` hook, which
recalculates its clocks from their start (D-205: the same "recalculate" rule) and writes one
history entry. A record closed meanwhile is skipped, counted, never forced. Progress goes to the
admin's personal channel after every batch; the job stays readable after.

The admin's rights are compiled again from the database (`subject_for`) before the run and
before each batch (lane B's #757 review): an admin who lost `sla.manage`, or was deactivated,
since asking fails the job (`rights_lost`) and no further record is touched.
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import Database
from app.core.errors import NotFound
from app.core.logging import get_logger
from app.core.tenancy import TenantContext
from app.modules.identity_access import Subject, subject_for
from app.modules.sla.events import SlaReapplyProgressed
from app.modules.sla.infra.models import SlaPolicy, SlaReapplyJob
from app.modules.sla.service.access import MANAGE, require
from app.modules.sla.service.registry import record_type
from app.shared.events import record_event
from app.shared.ids import new_id
from app.shared.tenants import PausedCategory, Refuse, each_tenant

log = get_logger(__name__)

BATCH = 50
QUEUED, RUNNING, DONE, FAILED = "queued", "running", "done", "failed"
RIGHTS_LOST, READ_ONLY, ERROR = "rights_lost", "read_only", "error"  # why a job failed
OPEN_STATES = ("running", "paused", "breached")  # a clock still counting (or past due, open)

# ADR-055 (D-201): a job that comes to run while the licence is read-only is refused, failed
# with `read_only` (labelled); the admin starts it again once the licence is restored.
WHEN_READ_ONLY = Refuse(PausedCategory.QUEUED_JOBS)


# The open records whose current application is an older version of the policy: what a job
# re-applies, and what the confirmation counts (one selection for both).
_STALE_WHERE = (
    " FROM sla_applications a"
    " WHERE a.current AND a.policy_id = :policy AND a.policy_version < :version"
    " AND EXISTS (SELECT 1 FROM sla_targets t WHERE t.record_id = a.record_id"
    " AND t.state = ANY(:states))"
)
# Fixed text only; every value is a bound parameter (`_stale_params`).
_STALE_IDS = "SELECT a.record_id" + _STALE_WHERE + " ORDER BY a.applied_at, a.record_id"
_STALE_COUNT = "SELECT count(*)" + _STALE_WHERE


def _stale_params(policy: SlaPolicy) -> dict[str, object]:
    return {"policy": policy.id, "version": policy.version, "states": list(OPEN_STATES)}


async def stale_records(session: AsyncSession, policy: SlaPolicy) -> list[uuid.UUID]:
    """The open records whose current application is an older version of the policy."""
    rows = await session.execute(
        text(_STALE_IDS),
        _stale_params(policy),
    )
    return [row.record_id for row in rows]


async def _policy(
    session: AsyncSession, subject: Subject, code: str, policy_id: uuid.UUID
) -> SlaPolicy:
    """The live policy of a record type that can be re-applied (needs `sla.manage`)."""
    require(subject, MANAGE)
    policy = await session.scalar(
        select(SlaPolicy).where(
            SlaPolicy.id == policy_id,
            SlaPolicy.record_type == code,
            SlaPolicy.deleted_at.is_(None),
        )
    )
    rtype = record_type(code)
    if policy is None or rtype is None or rtype.reapply is None:
        raise NotFound(code="sla_policy_not_found")
    return policy


async def count(
    session: AsyncSession, subject: Subject, code: str, policy_id: uuid.UUID
) -> tuple[int, int]:
    """(open records a re-apply would move now, the version they would move to): nothing runs.

    Shown in the confirmation (QA 12-08, F3) so an admin sees how many records change first.
    """
    policy = await _policy(session, subject, code, policy_id)
    found = await session.scalar(text(_STALE_COUNT), _stale_params(policy))
    return int(found or 0), policy.version


async def start(
    session: AsyncSession, subject: Subject, code: str, policy_id: uuid.UUID
) -> SlaReapplyJob:
    """Queue the job for the open records on an older version (none: done at once, total 0)."""
    policy = await _policy(session, subject, code, policy_id)
    records = await stale_records(session, policy)
    now = datetime.now(UTC)
    job = SlaReapplyJob(
        id=new_id(),
        tenant_id=subject.tenant_id,
        record_type=code,
        policy_id=policy.id,
        policy_version=policy.version,
        status=DONE if not records else QUEUED,
        record_ids=records,
        total=len(records),
        finished_at=now if not records else None,
        created_by=subject.user_id,
        updated_by=subject.user_id,
    )
    session.add(job)
    await session.flush()
    await _progress(session, job)
    return job


async def job(session: AsyncSession, subject: Subject, job_id: uuid.UUID) -> SlaReapplyJob:
    """One job (any SLA admin may read it: it holds counts and record IDs, no content)."""
    require(subject, MANAGE)
    found = await session.get(SlaReapplyJob, job_id)
    if found is None or found.deleted_at is not None:
        raise NotFound(code="sla_reapply_job_not_found")
    return found


async def _progress(session: AsyncSession, found: SlaReapplyJob) -> None:
    if found.created_by is None:  # pragma: no cover - jobs are only asked for by people
        return
    await record_event(
        session,
        SlaReapplyProgressed(
            job_id=found.id,
            requested_by=found.created_by,
            status=found.status,
            processed=found.processed,
            total=found.total,
        ),
        aggregate_id=found.id,
        aggregate_version=found.version,
    )


# --- the worker ---------------------------------------------------------------------------------


async def run_sla_reapply_jobs(database: Database, settings: Settings) -> None:
    """Schedule: every tenant's queued jobs (and any a stopped run left running), oldest first."""
    del settings
    async for turn in each_tenant(
        database, purpose="sla__reapply_jobs", when_read_only=WHEN_READ_ONLY
    ):
        tenant = turn.tenant_id
        if not turn.writable:
            await _refuse_all(database, tenant)
            continue
        while (ref := await _next(database, tenant)) is not None:
            try:
                await _run(database, tenant, ref)
            except Exception:  # one broken job must not stop the others; it is logged
                log.exception("sla_reapply_job_failed", job_id=str(ref[0]))
                await _finish(database, tenant, ref, failed=True)


async def _refuse_all(database: Database, tenant: uuid.UUID) -> None:
    """Every queued or running job of a read-only tenant fails with `read_only`, untouched."""
    while (ref := await _next(database, tenant)) is not None:
        async with database.tenant_session(TenantContext(tenant, ref[1])) as session:
            found = await session.get(SlaReapplyJob, ref[0], with_for_update=True)
            if found is None or found.status in {DONE, FAILED}:  # pragma: no cover - a race
                continue
            found.status, found.failure_code = FAILED, READ_ONLY
            found.finished_at = datetime.now(UTC)
            found.version += 1
            await _progress(session, found)


async def _next(database: Database, tenant: uuid.UUID) -> tuple[uuid.UUID, uuid.UUID] | None:
    async with database.tenant_session(TenantContext(tenant)) as session:
        row = (
            await session.execute(
                select(SlaReapplyJob.id, SlaReapplyJob.created_by)
                .where(
                    SlaReapplyJob.status.in_((QUEUED, RUNNING)),
                    SlaReapplyJob.deleted_at.is_(None),
                )
                .order_by(SlaReapplyJob.created_at, SlaReapplyJob.id)
                .limit(1)
            )
        ).one_or_none()
        if row is None:
            return None
        if row.created_by is None:  # pragma: no cover - jobs are only asked for by people
            found = await session.get(SlaReapplyJob, row.id)
            if found is not None:
                found.status = FAILED
            return None
    return row.id, row.created_by


async def _may_run(session: AsyncSession, found: SlaReapplyJob) -> bool:
    """Whether the admin who asked still holds `sla.manage` now (a deactivated one holds none).

    Otherwise the job fails here (`rights_lost`), with its progress event.
    """
    if found.created_by is not None:
        subject = await subject_for(session, found.tenant_id, found.created_by)
        if subject.holds(MANAGE):
            return True
    found.status, found.failure_code = FAILED, RIGHTS_LOST
    found.finished_at = datetime.now(UTC)
    found.version += 1
    await _progress(session, found)
    return False


async def _run(database: Database, tenant: uuid.UUID, ref: tuple[uuid.UUID, uuid.UUID]) -> None:
    job_id, requester = ref
    context = TenantContext(tenant, requester)  # each record's history names the admin
    async with database.tenant_session(context) as session:
        found = await session.get(SlaReapplyJob, job_id, with_for_update=True)
        if found is None or not await _may_run(session, found):
            return
        remaining = list(found.record_ids[found.processed :])
        if found.status != RUNNING:
            found.status, found.started_at = RUNNING, datetime.now(UTC)
            found.version += 1
            await _progress(session, found)
    for offset in range(0, len(remaining), BATCH):
        async with database.tenant_session(context) as session:
            if not await _batch(session, job_id, remaining[offset : offset + BATCH]):
                return
    await _finish(database, tenant, ref)


async def _batch(session: AsyncSession, job_id: uuid.UUID, record_ids: list[uuid.UUID]) -> bool:
    """One batch; False when the job stopped (the admin's rights went, or it is gone)."""
    found = await session.get(SlaReapplyJob, job_id, with_for_update=True)
    if found is None or found.created_by is None:  # pragma: no cover - never hard-deleted
        return False
    if not await _may_run(session, found):
        return False
    rtype = record_type(found.record_type)
    hook = rtype.reapply if rtype else None
    for record_id in record_ids:
        applied = False
        if hook is not None:
            async with session.begin_nested():
                applied = await hook(
                    session, record_id, actor=found.created_by, now=datetime.now(UTC)
                )
        if applied:
            found.done_count += 1
        else:
            found.skipped_count += 1  # closed, trashed or gone since it was asked
        found.processed += 1
    found.version += 1
    await _progress(session, found)
    return True


async def _finish(
    database: Database,
    tenant: uuid.UUID,
    ref: tuple[uuid.UUID, uuid.UUID],
    *,
    failed: bool = False,
) -> None:
    async with database.tenant_session(TenantContext(tenant, ref[1])) as session:
        found = await session.get(SlaReapplyJob, ref[0], with_for_update=True)
        if found is None or found.status in {DONE, FAILED}:
            return
        found.status = FAILED if failed else DONE
        found.failure_code = ERROR if failed else None
        found.finished_at = datetime.now(UTC)
        found.version += 1
        await _progress(session, found)
