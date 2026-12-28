"""Running an import (ADR-061 §4): read, check or apply in batches, record, resume, finish.

The worker calls `process(database, tenant, run_id, reader_for)` for a queued run. Rows come
from the run's reader (an upload, a file drop, a REST pull) through `domain.limited`; each batch
is its own transaction: at most BATCH rows or BATCH_SECONDS. A dry run's batch goes through the
target inside a savepoint that is always rolled back (no record, number, history, event or audit
stays); a real run's batch is the target's own `apply` (its write strategy), and the batch's
outcomes, its kept rows and `resume_after` are written in the SAME transaction, so a worker
that dies resumes after the last committed row (a replayable reader) and nothing is made twice.

The core never writes a module's table: the target does, through the module's services.
"""

import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import Database
from app.core.tenancy import TenantContext
from app.shared.events import record_event
from app.shared.imports import domain
from app.shared.imports.domain import (
    Counts,
    DuplicateKeys,
    ImportActorType,
    ImportOutcome,
    ImportRowState,
    ImportRunMode,
    ImportRunStatus,
    ImportTrigger,
    LimitExceeded,
    SourceRow,
)
from app.shared.imports.events import ImportRunChanged
from app.shared.imports.models import ImportRow, ImportRun
from app.shared.imports.ports import (
    ImportActor,
    Problem,
    RowInput,
    RowResult,
    RunContext,
    Target,
    target,
)

# How a run's rows are read: given the run (in a session of its tenant), its reader.
ReaderFor = Callable[[AsyncSession, ImportRun], Awaitable[domain.RowReader]]

MAX_KEPT_PROBLEMS = 20  # per row: what a person can act on; the rest are counted, not kept
UNEXPECTED = "unexpected"
TARGET_GONE = "import_target_unavailable"
# A non-replayable reader (a REST pull) restarts its read from row 1 and relies on the match key
# not to make a record twice; with no match key it can't restart safely, so it applies nothing.
RESTART_NEEDS_MATCH_KEY = "import_restart_needs_match_key"


def actor_of(run: ImportRun) -> ImportActor:
    """Who the run acts as."""
    return ImportActor(run.tenant_id, ImportActorType(run.actor_type), run.actor_id)


def context_of(run: ImportRun) -> RunContext:
    """What the target knows of the run."""
    return RunContext(
        run_id=run.id,
        trigger=ImportTrigger(run.trigger),
        source_kind=run.source_kind,
        source_id=run.source_id,
        scope=dict(run.scope),
        mode=ImportRunMode(run.mode),
        match_key=run.match_key,
        dry_run=run.dry_run,
    )


def counts_of(run: ImportRun) -> Counts:
    """The run's tally as stored."""
    return Counts(
        total=run.total,
        processed=run.processed,
        created=run.created_count,
        updated=run.updated_count,
        unchanged=run.unchanged_count,
        skipped=run.skipped_count,
        failed=run.failed_count,
        needs_review=run.needs_review_count,
        awaiting_review=run.awaiting_review_count,
    )


def _store_counts(run: ImportRun, counts: Counts) -> None:
    run.total = counts.total
    run.processed = counts.processed
    run.created_count = counts.created
    run.updated_count = counts.updated
    run.unchanged_count = counts.unchanged
    run.skipped_count = counts.skipped
    run.failed_count = counts.failed
    run.needs_review_count = counts.needs_review
    run.awaiting_review_count = counts.awaiting_review


async def changed(session: AsyncSession, run: ImportRun) -> None:
    """Tell the run's screens it moved (IDs and counts only), in this transaction."""
    await record_event(
        session,
        ImportRunChanged(
            run_id=run.id,
            target=run.target,
            actor_id=run.actor_id,
            status=run.status,
            processed=run.processed,
            total=run.total,
            awaiting_review=run.awaiting_review_count,
            version=run.version,
        ),
        aggregate_id=run.id,
        aggregate_version=run.version,
    )


def _session_context(run_tenant: uuid.UUID, actor: ImportActor) -> TenantContext:
    # A run acts as its actor (history, audit, app.user_id): the person, or a scheduled source's
    # service identity, itself a user row of type `service` (lane B's run-as rule, lane A's I1).
    return TenantContext(run_tenant, actor.actor_id)


@dataclass(slots=True)
class _Job:
    """One run's fixed parts while it is processed."""

    database: Database
    tenant: uuid.UUID
    run_id: uuid.UUID
    target: Target
    actor: ImportActor
    context: RunContext
    keys: DuplicateKeys = field(default_factory=DuplicateKeys)
    mapping: Sequence[str] = ()
    prepared: Any = None  # Any: the target's own lookups, made once per job

    def session(self) -> Any:  # noqa: ANN401 - the database's tenant session context manager
        """A transaction as the run's actor."""
        return self.database.tenant_session(_session_context(self.tenant, self.actor))


async def process(
    database: Database, tenant: uuid.UUID, run_id: uuid.UUID, reader_for: ReaderFor
) -> None:
    """Read and check, or apply, one queued (or interrupted) run to its end."""
    async with database.tenant_session(TenantContext(tenant)) as session:
        run = await session.get(ImportRun, run_id, with_for_update=True)
        if run is None or ImportRunStatus(run.status) not in domain.ACTIVE:
            return
        if run.cancel_requested:  # asked before it started (a removed source): nothing read
            await _cancelled(session, run)
            return
        opened = await _open(session, run, reader_for)
        if opened is None:
            return
        found, reader, resuming = opened
        if not resuming:  # a fresh run, or a non-replayable one starting its read again
            _store_counts(run, Counts())
            run.resume_after = None
        run.status = (ImportRunStatus.READING if run.dry_run else ImportRunStatus.RUNNING).value
        run.started_at = run.started_at or datetime.now(UTC)
        header = [heading[: domain.MAX_CELL_CHARS] for heading in reader.header()]
        run.header = header or run.header
        run.version += 1
        await changed(session, run)
        job = _Job(database, tenant, run_id, found, actor_of(run), context_of(run))
        job.mapping = list(run.mapping or [])
        after = (run.resume_after or 0) if resuming else 0
        limits = found.limits.within(domain.Limits())
    try:
        finished = await _batches(job, domain.limited(reader.rows(), limits), after)
    except (LimitExceeded, domain.ReaderRefused) as refused:
        row = refused.row if isinstance(refused, LimitExceeded) else None
        async with job.session() as session:
            run = await session.get(ImportRun, run_id, with_for_update=True)
            if run is not None:
                await _fail(session, run, refused.code, row)
        return
    if finished:
        await _finish(job)


async def _open(
    session: AsyncSession, run: ImportRun, reader_for: ReaderFor
) -> tuple[Target, domain.RowReader, bool] | None:
    """The run's target and reader, and whether it resumes; None when it can't start now.

    None leaves the run queued (a reader not ready yet) or failed (its target gone, its reader
    refused, or a non-replayable restart with no match key). The cancel check stays before this,
    so a cancelled run never opens its reader.
    """
    found = target(run.target)
    if found is None:
        await _fail(session, run, TARGET_GONE)
        return None
    try:
        reader = await reader_for(session, run)
    except domain.ReaderNotReady:
        return None  # still queued: the next tick tries again (an upload's scan)
    except domain.ReaderRefused as refused:
        await _fail(session, run, refused.code)  # nothing read, nothing applied
        return None
    resuming = run.resume_after is not None and reader.replayable
    if run.resume_after is not None and not resuming and not await _read_again(session, run):
        return None
    return found, reader, resuming


async def _read_again(session: AsyncSession, run: ImportRun) -> bool:
    """A non-replayable run that died: ready to read from row 1 again, or failed (no match key).

    The first attempt's undecided kept rows (failed, skipped, open reviews) go in the same
    transaction as its counts, so the second read keeps each once. A review a person already
    decided stays, with its decision, decider and record (lane A's #1075 review): it is history,
    and a person's decision is never undone by a worker. It is never matched to a re-read row by
    its number (a live source's numbers move); the match key is what finds its record again, so
    the re-read updates it rather than making it twice (ADR-061 §3).
    """
    if not context_of(run).match_key:
        await _fail(session, run, RESTART_NEEDS_MATCH_KEY)
        return False
    await session.execute(
        delete(ImportRow).where(
            ImportRow.tenant_id == run.tenant_id,
            ImportRow.run_id == run.id,
            or_(ImportRow.state.is_(None), ImportRow.state == ImportRowState.OPEN.value),
        )
    )
    return True


async def _batches(job: _Job, rows: AsyncIterator[SourceRow], after: int) -> bool:
    """Every row after `after`, a batch at a time; False when the run was cancelled."""
    async with job.session() as session:
        job.prepared = await job.target.prepare(session, job.actor, job.context)
    pending: list[SourceRow] = []
    async for row in rows:
        if row.number <= after:
            # Committed before a restart (a replayable reader): not applied again, but its key
            # is remembered, so a later copy is still refused (lane A's #988 review, point 2).
            job.keys.first_row(_key(job, domain.mapped(row.cells, job.mapping)), row.number)
            continue
        pending.append(row)
        if len(pending) >= domain.BATCH:
            left = await _one_batch(job, pending)
            if left is None:
                return False
            pending = left
    while pending:
        left = await _one_batch(job, pending)
        if left is None:
            return False
        pending = left
    return True


def _key(job: _Job, values: dict[str, str]) -> str:
    """A row's match key value ("" when the run has none)."""
    key_field = job.context.match_key
    return values.get(key_field, "") if key_field else ""


def _split(job: _Job, batch: Sequence[SourceRow]) -> tuple[list[RowInput], list[RowResult]]:
    """The batch's rows for the target, and the ones the core refuses itself.

    A row whose match key the file already had (§4) is refused by the core.
    """
    inputs: list[RowInput] = []
    early: list[RowResult] = []
    key_field = job.context.match_key
    for row in batch:
        values = domain.mapped(row.cells, job.mapping)
        first = job.keys.first_row(_key(job, values), row.number)
        if first is None:
            inputs.append(RowInput(row.number, values))
            continue
        problem = Problem(key_field or "row", domain.DUPLICATE_IN_FILE, {"row": first})
        early.append(RowResult(row.number, ImportOutcome.FAILED, problems=(problem,)))
    return inputs, early


async def _through_target(
    session: AsyncSession, job: _Job, inputs: Sequence[RowInput]
) -> Sequence[RowResult]:
    """The rows through the target, in a savepoint (always rolled back in a dry run)."""
    if not inputs:
        return []
    savepoint = await session.begin_nested()
    try:
        results = await job.target.apply(session, job.actor, job.context, job.prepared, inputs)
    except BaseException:
        await savepoint.rollback()
        raise
    if job.context.dry_run:
        await savepoint.rollback()  # a dry run changes nothing (§4)
    else:
        await savepoint.commit()
    return results


async def _one_batch(job: _Job, batch: list[SourceRow]) -> list[SourceRow] | None:
    """One transaction: the batch, its tally and its resume mark, committed together.

    Returns the rows the target left for the next batch (its time was up), or None when the
    run was cancelled.
    """
    async with job.session() as session:
        run = await session.get(ImportRun, job.run_id, with_for_update=True)
        if run is None or run.cancel_requested:
            if run is not None:
                await _cancelled(session, run)
            return None
        inputs, early = _split(job, batch)
        results = await _through_target(session, job, inputs)
        # Only the batch's unbroken run of finished rows counts now (lane A's #988 review,
        # point 1): a duplicate refused early but AFTER a row the target left for later waits
        # its turn, so `resume_after` never passes a row that was not applied.
        finished = {r.number: r for r in [*early, *results]}
        taken: list[RowResult] = []
        for row in batch:
            result = finished.get(row.number)
            if result is None:
                break
            taken.append(result)
        if not taken:
            msg = f"import target {job.target.code!r} applied no row of a batch"
            raise RuntimeError(msg)  # a target must take at least one row (the port's contract)
        counts = counts_of(run)
        for result in taken:
            counts.add(result.outcome)
            if result.outcome in domain.KEPT:
                session.add(_kept(run, result))
        _store_counts(run, counts)
        run.resume_after = taken[-1].number  # in this batch's own transaction (§4)
        run.version += 1
        await changed(session, run)
        return list(batch[len(taken) :])


def _kept(run: ImportRun, result: RowResult) -> ImportRow:
    """A row a person may need to see again: its problems (codes only) or its review."""
    return ImportRow(
        tenant_id=run.tenant_id,
        run_id=run.id,
        row_number=result.number,
        outcome=result.outcome.value,
        state=ImportRowState.OPEN.value if result.outcome is ImportOutcome.NEEDS_REVIEW else None,
        record_id=result.record_id,
        problems=[
            {"field": p.field, "code": p.code, "params": dict(p.params)}
            for p in list(result.problems)[:MAX_KEPT_PROBLEMS]
        ],
        review=dict(result.review) if result.review is not None else None,
        sources=dict(result.sources),
    )


async def _finish(job: _Job) -> None:
    async with job.session() as session:
        run = await session.get(ImportRun, job.run_id, with_for_update=True)
        if run is None or ImportRunStatus(run.status) in domain.FINISHED:
            return
        if run.cancel_requested:
            await _cancelled(session, run)
            return
        now = datetime.now(UTC)
        run.status = domain.next_status(
            ImportRunStatus(run.status), dry_run=run.dry_run, failed=False, cancelled=False
        ).value
        if run.total is None:
            run.total = run.processed
        run.finished_at = now
        run.version += 1
        await changed(session, run)


async def _fail(session: AsyncSession, run: ImportRun, code: str, row: int | None = None) -> None:
    run.status, run.failure, run.failure_row = ImportRunStatus.FAILED.value, code, row
    run.finished_at = datetime.now(UTC)
    run.version += 1
    await changed(session, run)


async def refuse(database: Database, tenant: uuid.UUID, run_id: uuid.UUID, code: str) -> None:
    """A queued run that can't run (a read-only licence): failed with a labelled code."""
    async with database.tenant_session(TenantContext(tenant)) as session:
        run = await session.get(ImportRun, run_id, with_for_update=True)
        if run is not None and ImportRunStatus(run.status) in domain.ACTIVE:
            await _fail(session, run, code)


async def _cancelled(session: AsyncSession, run: ImportRun) -> None:
    run.status = ImportRunStatus.CANCELLED.value
    run.finished_at = datetime.now(UTC)
    run.version += 1
    await changed(session, run)


__all__ = ["ReaderFor", "actor_of", "changed", "context_of", "counts_of", "process", "refuse"]
