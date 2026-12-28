# ruff: noqa: ARG001, ARG002 - the test target and reader implement the ports' full signatures,
# and the `widget` fixture is taken for its side effect (it registers the target)
"""The shared import core (ADR-061 S1), through a test target. Real PostgreSQL.

The test target "creates" a record by taking the tenant's next `TST` display number (a real,
tenant-scoped write that a rollback gives back), so the counter tells exactly how many records a
run really made: a dry run must leave it untouched, a resumed run must not count a row twice.
Rows come from an in-memory reader (uploads need object storage; their API tests run in CI).
"""

import json
import uuid
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import asyncpg
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.database import Database, create_engine
from app.core.tenancy import TenantContext
from app.shared.db.display_ids import next_display_id
from app.shared.imports import domain, runs
from app.shared.imports.domain import (
    FieldSpec,
    ImportActorType,
    ImportOutcome,
    ImportRunStatus,
    Limits,
    SourceRow,
)
from app.shared.imports.models import ImportRow, ImportRun
from app.shared.imports.ports import (
    ImportActor,
    Problem,
    RowInput,
    RowResult,
    RunContext,
    register_target,
    unregister_target,
)
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import Org, World

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world"]  # the fixture, re-used

CODE = "tests.widget"
DIED = "worker died"


class WidgetTarget:
    """Rows named "bad" fail, "review" need review, the rest take the next TST number."""

    code = CODE
    feature = "incident"
    permission = "incidents.view"
    limits = Limits(max_columns=5)
    crash_after: int | None = None  # raise once this many rows were applied (a dying worker)
    per_call: int | None = None  # take at most this many rows a call (its time was up)
    review_record: uuid.UUID | None = None  # the record a row in review is about
    refuse_resolve = False  # resolve answers FAILED (lane A's review of decide(), 12-25)
    applied = 0

    def fields(self) -> Sequence[FieldSpec]:
        return [
            FieldSpec("key", "f.key", match_key=True),
            FieldSpec("name", "f.name", required=True),
        ]

    async def prepare(self, session: Any, actor: ImportActor, context: RunContext) -> None:  # noqa: ANN401
        return None

    async def check(self, *_: Any) -> Sequence[RowResult]:  # noqa: ANN401
        return []

    async def apply(
        self,
        session: Any,  # noqa: ANN401 - AsyncSession
        actor: ImportActor,
        context: RunContext,
        prepared: Any,  # noqa: ANN401
        rows: Sequence[RowInput],
    ) -> Sequence[RowResult]:
        found: list[RowResult] = []
        for row in rows:
            if self.per_call is not None and len(found) >= self.per_call:
                break  # the rest go to the core's next batch
            name = row.values.get("name", "")
            if name == "bad":
                found.append(
                    RowResult(
                        row.number,
                        ImportOutcome.FAILED,
                        problems=(Problem("name", "invalid_value"),),
                    )
                )
                continue
            if name == "review":
                found.append(
                    RowResult(
                        row.number,
                        ImportOutcome.NEEDS_REVIEW,
                        record_id=self.review_record,
                        review={"candidates": 2, "secret": "hidden"},
                    )
                )
                continue
            if self.crash_after is not None and self.applied >= self.crash_after:
                self.crash_after = None
                raise RuntimeError(DIED)
            await next_display_id(session, "TST")
            self.applied += 1
            found.append(RowResult(row.number, ImportOutcome.CREATED, record_id=uuid.uuid4()))
        return found

    async def resolve(
        self,
        session: Any,  # noqa: ANN401 - AsyncSession
        actor: ImportActor,
        context: RunContext,
        row: RowInput,
        *,
        decision: Any,  # noqa: ANN401 - ImportDecision
        merge_into: uuid.UUID | None,
    ) -> RowResult:
        if self.refuse_resolve:  # the target refuses the person's decision (a serial taken, ...)
            await next_display_id(session, "TST")  # a write made before refusing: rolled back
            return RowResult(
                row.number,
                ImportOutcome.FAILED,
                problems=(Problem("serial", "value_taken", {"tag": "AST-7"}),),
            )
        await next_display_id(session, "TST")  # accepted: made like any row
        return RowResult(row.number, ImportOutcome.CREATED, record_id=uuid.uuid4())

    hidden: frozenset[uuid.UUID] = frozenset()  # records the reader may not see

    async def visible(
        self,
        session: Any,  # noqa: ANN401 - AsyncSession
        actor: ImportActor,
        record_ids: Sequence[uuid.UUID | None],
    ) -> Sequence[bool]:
        return [record_id not in self.hidden for record_id in record_ids]

    async def review_for(
        self,
        session: Any,  # noqa: ANN401 - AsyncSession
        actor: ImportActor,
        reviews: Sequence[Any],
    ) -> Sequence[Any]:
        # ADR-047 stand-in: "secret" is a field hidden from every reader.
        return [
            None if r is None else {k: v for k, v in r.items() if k != "secret"} for r in reviews
        ]

    def mentions(self, review: Any, person_id: uuid.UUID) -> bool:  # noqa: ANN401
        return str(review.get("person")) == str(person_id)

    async def concerns(self, *_: Any) -> Sequence[uuid.UUID]:  # noqa: ANN401
        return []


@dataclass
class ListReader:
    """Rows from memory (header row 1, data from row 2)."""

    header_row: Sequence[str]
    data: Sequence[Sequence[str]]
    replayable: bool = True

    def header(self) -> Sequence[str]:
        return self.header_row

    async def rows(self) -> AsyncIterator[SourceRow]:
        for number, cells in enumerate(self.data, start=2):
            yield SourceRow(number, list(cells))


@pytest.fixture
def widget() -> Any:  # noqa: ANN401 - the registered test target
    target = WidgetTarget()
    register_target(target)
    yield target
    unregister_target(CODE)


async def _db(world: World) -> Database:
    return Database(create_engine(world.db.app_url, application_name="tests", use_null_pool=True))


async def _new_run(world: World, org: Org, *, dry_run: bool, **over: Any) -> uuid.UUID:  # noqa: ANN401
    database = await _db(world)
    try:
        async with database.tenant_session(TenantContext(org.tenant, org.admin)) as session:
            values: dict[str, Any] = {
                "tenant_id": org.tenant,
                "target": CODE,
                "actor_type": ImportActorType.USER.value,
                "actor_id": org.admin,
                "mode": "add_update",
                "match_key": "key",
                "mapping": ["key", "name"],
                "dry_run": dry_run,
                "status": ImportRunStatus.QUEUED.value,
                **over,
            }
            run = ImportRun(**values)
            session.add(run)
            await session.flush()
            return run.id
    finally:
        await database.dispose()


async def _process(world: World, org: Org, run_id: uuid.UUID, reader: ListReader) -> None:
    database = await _db(world)

    async def read(session: Any, run: ImportRun) -> ListReader:  # noqa: ANN401
        return reader

    try:
        await runs.process(database, org.tenant, run_id, read)
    finally:
        await database.dispose()


async def _run(world: World, org: Org, run_id: uuid.UUID) -> dict[str, Any]:
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        row = await conn.fetchrow("SELECT * FROM import_runs WHERE id = $1", run_id)
        assert row is not None
        return dict(row)
    finally:
        await conn.close()


async def _counter(world: World, org: Org) -> int:
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        value = await conn.fetchval(
            "SELECT last_value FROM display_id_sequences WHERE tenant_id = $1 AND prefix = 'TST'",
            org.tenant,
        )
        return int(value or 0)
    finally:
        await conn.close()


async def _kept(world: World, run_id: uuid.UUID) -> list[dict[str, Any]]:
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        rows = await conn.fetch(
            "SELECT row_number, outcome, state, problems FROM import_rows WHERE run_id = $1"
            " ORDER BY row_number",
            run_id,
        )
        return [{**dict(r), "problems": json.loads(r["problems"])} for r in rows]
    finally:
        await conn.close()


def _file(*names: str) -> ListReader:
    return ListReader(["Key", "Name"], [[f"K{i}", n] for i, n in enumerate(names)])


async def test_a_dry_run_checks_every_row_and_leaves_no_trace(world: World, widget: Any) -> None:  # noqa: ANN401
    a = world.a
    run_id = await _new_run(world, a, dry_run=True)
    await _process(world, a, run_id, _file("one", "bad", "review", "two"))
    run = await _run(world, a, run_id)
    assert run["status"] == ImportRunStatus.CHECKED.value
    assert (run["created_count"], run["failed_count"], run["needs_review_count"]) == (2, 1, 1)
    assert (run["processed"], run["total"]) == (4, 4)
    assert await _counter(world, a) == 0  # nothing was really made: the batch was rolled back
    kept = await _kept(world, run_id)
    assert [(k["row_number"], k["outcome"], k["state"]) for k in kept] == [
        (3, "failed", None),
        (4, "needs_review", "open"),
    ]
    assert "bad" not in str(kept[0]["problems"])  # codes only, never the cell's text


async def test_a_real_run_makes_each_row_once(world: World, widget: Any) -> None:  # noqa: ANN401
    a = world.a
    before = await _counter(world, a)
    run_id = await _new_run(world, a, dry_run=False)
    await _process(world, a, run_id, _file("one", "two", "three"))
    run = await _run(world, a, run_id)
    assert (run["status"], run["created_count"], run["resume_after"]) == ("done", 3, 4)
    assert await _counter(world, a) == before + 3


async def test_a_match_key_repeated_in_a_later_batch_is_refused(world: World, widget: Any) -> None:  # noqa: ANN401
    a = world.a
    names = [f"n{i}" for i in range(domain.BATCH + 10)]
    data = [[f"K{i}", n] for i, n in enumerate(names)]
    data.append(["K1", "again"])  # row 1's key again, in the second batch
    run_id = await _new_run(world, a, dry_run=True)
    await _process(world, a, run_id, ListReader(["Key", "Name"], data))
    run = await _run(world, a, run_id)
    assert run["failed_count"] == 1
    kept = await _kept(world, run_id)
    assert kept[-1]["problems"][0]["code"] == domain.DUPLICATE_IN_FILE
    assert kept[-1]["problems"][0]["params"] == {"row": 3}


async def test_a_run_that_dies_resumes_after_its_last_committed_row(
    world: World,
    widget: Any,  # noqa: ANN401
) -> None:
    """Lane A's point 3: kill-and-rerun makes nothing twice (resume_after in the batch's own
    transaction)."""
    a = world.a
    before = await _counter(world, a)
    total = domain.BATCH + 30
    widget.crash_after = domain.BATCH  # the second batch's first row kills the worker
    run_id = await _new_run(world, a, dry_run=False)
    reader = ListReader(["Key", "Name"], [[f"K{i}", f"n{i}"] for i in range(total)])
    with pytest.raises(RuntimeError, match="worker died"):
        await _process(world, a, run_id, reader)
    mid = await _run(world, a, run_id)
    assert (mid["status"], mid["resume_after"]) == ("running", domain.BATCH + 1)
    assert await _counter(world, a) == before + domain.BATCH  # the first batch, committed
    await _process(world, a, run_id, reader)  # the worker again
    run = await _run(world, a, run_id)
    assert (run["status"], run["created_count"]) == ("done", total)
    assert await _counter(world, a) == before + total  # each row made exactly once


async def test_a_cap_stops_the_run_with_its_row(world: World, widget: Any) -> None:  # noqa: ANN401
    a = world.a
    run_id = await _new_run(world, a, dry_run=True)
    wide = ListReader(["Key", "Name"], [["K0", "ok"], ["K1", "a", "b", "c", "d", "e", "f"]])
    await _process(world, a, run_id, wide)
    run = await _run(world, a, run_id)
    assert (run["status"], run["failure"], run["failure_row"]) == (
        "failed",
        domain.TOO_MANY_COLUMNS,
        3,
    )


async def test_cancel_stops_before_the_next_batch(world: World, widget: Any) -> None:  # noqa: ANN401
    a = world.a
    run_id = await _new_run(world, a, dry_run=True, cancel_requested=True)
    await _process(world, a, run_id, _file("one"))
    assert (await _run(world, a, run_id))["status"] == "cancelled"


async def test_one_active_run_per_source_and_no_source_for_a_person(world: World) -> None:
    """Lane A's point 4 and lane B's B4, held by the database too."""
    a = world.a
    source = uuid.uuid4()
    await _new_run(
        world, a, dry_run=False, source_id=source, actor_type=ImportActorType.SYSTEM.value,
        trigger="scheduled",
    )  # fmt: skip
    with pytest.raises(IntegrityError):
        await _new_run(
            world, a, dry_run=False, source_id=source, actor_type=ImportActorType.SYSTEM.value,
            trigger="scheduled",
        )  # fmt: skip
    with pytest.raises(IntegrityError):  # a person's run never carries a source
        await _new_run(world, a, dry_run=False, source_id=uuid.uuid4())


async def test_rls_another_tenant_never_sees_or_writes_runs(world: World) -> None:
    a, b = world.a, world.b
    run_id = await _new_run(world, a, dry_run=True)
    database = await _db(world)
    try:
        async with database.tenant_session(TenantContext(b.tenant)) as session:
            assert (
                await session.execute(select(ImportRun).where(ImportRun.id == run_id))
            ).all() == []
            assert (
                await session.execute(select(ImportRow).where(ImportRow.run_id == run_id))
            ).all() == []

        async def a_run_for_a_from_b() -> None:
            async with database.tenant_session(TenantContext(b.tenant)) as session:
                session.add(
                    ImportRun(
                        tenant_id=a.tenant, target=CODE, actor_type="user", actor_id=b.admin,
                        mode="add", dry_run=True,
                    )
                )  # fmt: skip
                await session.flush()

        with pytest.raises(Exception):  # noqa: B017, PT011 - RLS WITH CHECK refuses the insert
            await a_run_for_a_from_b()
    finally:
        await database.dispose()


async def test_a_row_in_review_is_decided_once_by_a_person(world: World, widget: Any) -> None:  # noqa: ANN401
    """ADR-061 §5 and lane B's B3: accept goes through the target's resolve as the person; the
    row is decided once (a second decision is refused), with If-Match; a stranger gets 404."""
    from app.core.errors import Conflict, NotFound  # noqa: PLC0415 - this test only
    from app.modules.identity_access import subject_for  # noqa: PLC0415
    from app.modules.system.service import imports as service  # noqa: PLC0415
    from app.shared.imports.domain import ImportDecision  # noqa: PLC0415

    a = world.a
    before = await _counter(world, a)
    run_id = await _new_run(world, a, dry_run=False)
    await _process(world, a, run_id, _file("one", "review"))
    assert (await _run(world, a, run_id))["awaiting_review_count"] == 1
    database = await _db(world)
    try:
        async with database.tenant_session(TenantContext(a.tenant, a.admin)) as session:
            row = (
                await session.execute(select(ImportRow).where(ImportRow.run_id == run_id))
            ).scalar_one()
            admin = await subject_for(session, a.tenant, a.admin)
            stranger = await subject_for(session, a.tenant, a.requester)
            with pytest.raises(NotFound):
                await service.decide(
                    session, stranger, run_id, row.id, decision=ImportDecision.ACCEPT,
                    merge_into=None, expected_version=row.version,
                )  # fmt: skip
            with pytest.raises(Conflict):
                await service.decide(
                    session, admin, run_id, row.id, decision=ImportDecision.ACCEPT,
                    merge_into=None, expected_version=row.version + 7,
                )  # fmt: skip
            decided = await service.decide(
                session, admin, run_id, row.id, decision=ImportDecision.ACCEPT,
                merge_into=None, expected_version=row.version,
            )  # fmt: skip
            assert (decided.state, decided.decided_by) == ("accepted", a.admin)
            with pytest.raises(Conflict):
                await service.decide(
                    session, admin, run_id, row.id, decision=ImportDecision.REJECT,
                    merge_into=None, expected_version=decided.version,
                )  # fmt: skip
    finally:
        await database.dispose()
    assert (await _run(world, a, run_id))["awaiting_review_count"] == 0
    assert await _counter(world, a) == before + 2  # the row "one" and the accepted one


async def test_a_refused_decision_leaves_the_row_open_and_says_why(
    world: World,
    widget: Any,  # noqa: ANN401 - the fake target
) -> None:
    """Lane A's review (12-25): a target whose resolve answers FAILED decides nothing. The person
    gets a 422 with the target's labelled code; the row stays open at its version and in the
    queue; no decision event is written; the target's own writes roll back with it."""
    from app.core.errors import ValidationFailed  # noqa: PLC0415 - this test only
    from app.modules.identity_access import subject_for  # noqa: PLC0415
    from app.modules.system.service import imports as service  # noqa: PLC0415
    from app.shared.imports.domain import ImportDecision  # noqa: PLC0415

    a = world.a
    run_id = await _new_run(world, a, dry_run=False)
    await _process(world, a, run_id, _file("one", "review"))
    before = await _counter(world, a)
    database = await _db(world)
    widget.refuse_resolve = True
    try:
        async with database.tenant_session(TenantContext(a.tenant, a.admin)) as session:
            row = (
                await session.execute(select(ImportRow).where(ImportRow.run_id == run_id))
            ).scalar_one()
            version = row.version

        async def accept() -> None:
            # Its own transaction, as a request's: the refusal rolls back everything in it.
            async with database.tenant_session(TenantContext(a.tenant, a.admin)) as session:
                admin = await subject_for(session, a.tenant, a.admin)
                await service.decide(
                    session, admin, run_id, row.id, decision=ImportDecision.ACCEPT,
                    merge_into=None, expected_version=version,
                )  # fmt: skip

        with pytest.raises(ValidationFailed) as refused:
            await accept()
    finally:
        widget.refuse_resolve = False
        await database.dispose()
    (error,) = refused.value.errors
    assert (error.field, error.code, error.params) == (
        "values.serial",
        "value_taken",
        {"tag": "AST-7"},
    )
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        kept = await conn.fetchrow(
            "SELECT state, version, decided_by FROM import_rows WHERE id = $1", row.id
        )
        events = await conn.fetchval(
            "SELECT count(*) FROM outbox_events WHERE tenant_id = $1 AND event_type = $2",
            a.tenant,
            "system.import_row.decided",
        )
    finally:
        await conn.close()
    assert kept is not None
    assert (kept["state"], kept["version"], kept["decided_by"]) == ("open", version, None)
    assert events == 0
    assert (await _run(world, a, run_id))["awaiting_review_count"] == 1
    assert await _counter(world, a) == before  # the refused resolve's own write rolled back


async def _sql(world: World, statement: str, *args: Any) -> None:  # noqa: ANN401
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        await conn.execute(statement, *args)
    finally:
        await conn.close()


async def test_retention_expires_old_reviews_and_drops_old_runs(world: World, widget: Any) -> None:  # noqa: ANN401
    """ADR-061 §10 B6: a row left in review expires (its payload blanked), and a run past its
    retention goes with its rows. (File deletion goes through the files service: CI.)"""
    from app.core.config import get_settings  # noqa: PLC0415
    from app.modules.system.service import imports as service  # noqa: PLC0415

    a = world.a
    reviewed = await _new_run(world, a, dry_run=False)
    await _process(world, a, reviewed, _file("review"))
    await _sql(
        world, "UPDATE import_rows SET created_at = now() - interval '100 days' WHERE run_id = $1",
        reviewed,
    )  # fmt: skip
    old = await _new_run(world, a, dry_run=True)
    await _process(world, a, old, _file("one"))
    await _sql(
        world, "UPDATE import_runs SET finished_at = now() - interval '400 days' WHERE id = $1", old
    )
    database = await _db(world)
    try:
        await service._purge_tenant(  # noqa: SLF001 - one tenant's retention, without file storage
            database,
            None,  # type: ignore[arg-type]  # no file storage here: these runs have no file
            a.tenant,
            get_settings(),
            datetime.now(UTC),
        )
    finally:
        await database.dispose()
    kept = await _kept(world, reviewed)
    assert [(k["state"], k["problems"]) for k in kept] == [("expired", [])]
    assert (await _run(world, a, reviewed))["awaiting_review_count"] == 0
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        assert await conn.fetchval("SELECT count(*) FROM import_runs WHERE id = $1", old) == 0
    finally:
        await conn.close()


async def _erase(world: World, org: Org, person: uuid.UUID) -> dict[str, int]:
    """Every phase of the import slice of one person's erasure, to its end; the totals."""
    from app.modules.system.service.import_erasure import PORT  # noqa: PLC0415 - tests only

    totals = {"import_files_deleted": 0, "import_rows_blanked": 0}
    cursor: str | None = None
    database = await _db(world)
    try:
        for _ in range(50):
            async with database.tenant_session(TenantContext(org.tenant)) as session:
                batch = await PORT.erase_person(
                    session, person, successor_id=org.admin, keep_files={},
                    now=datetime.now(UTC), cursor=cursor,
                )  # fmt: skip
            for kind, count in batch.counts.items():
                totals[kind] += count
            cursor = batch.cursor
            if cursor is None:
                return totals
    finally:
        await database.dispose()
    msg = "the erasure never finished"
    raise AssertionError(msg)


async def test_erasure_reaches_imports_as_actor_and_as_subject(world: World, widget: Any) -> None:  # noqa: ANN401
    """ADR-061 §10 B6 (lane B): as the run's actor, the run's headings and rows are blanked;
    as a subject, the rows whose record is them, and rows in review naming them. Counts stay."""
    a = world.a
    person = uuid.uuid4()  # this test's own actor: the module's other runs aren't counted
    theirs = await _new_run(world, a, dry_run=False, actor_id=person)
    await _process(world, a, theirs, _file("bad", "review"))
    first = await _erase(world, a, person)
    assert first["import_rows_blanked"] == 2
    assert (await _run(world, a, theirs))["header"] is None
    assert [(k["problems"], k["state"]) for k in await _kept(world, theirs)] == [
        ([], None),
        ([], "open"),
    ]
    again = await _erase(world, a, person)
    assert again["import_rows_blanked"] == 0  # idempotent
    run = await _run(world, a, theirs)
    assert (run["failed_count"], run["needs_review_count"]) == (1, 1)  # counts stay
    # As a subject: a row whose record is them, and a row in review naming them.
    about, named = uuid.uuid4(), uuid.uuid4()
    other = await _new_run(world, a, dry_run=False)
    await _process(world, a, other, _file("bad", "review", "review"))
    kept = await _kept(world, other)
    await _sql(
        world,
        "UPDATE import_rows SET record_id = $1 WHERE run_id = $2 AND row_number = $3",
        about,
        other,
        kept[0]["row_number"],
    )
    await _sql(
        world,
        "UPDATE import_rows SET review = $1::jsonb WHERE run_id = $2 AND row_number = $3",
        json.dumps({"person": str(named)}),
        other,
        kept[2]["row_number"],
    )
    assert (await _erase(world, a, about))["import_rows_blanked"] == 1
    assert (await _erase(world, a, named))["import_rows_blanked"] == 1
    assert (await _kept(world, other))[0]["problems"] == []  # the row about their record
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        reviews = await conn.fetch(
            "SELECT row_number, review IS NULL AS blank FROM import_rows"
            " WHERE run_id = $1 AND outcome = 'needs_review' ORDER BY row_number",
            other,
        )
    finally:
        await conn.close()
    assert [r["blank"] for r in reviews] == [False, True]  # only the row naming them


async def test_erasure_blanks_an_actors_rows_after_the_file_is_gone(
    world: World,
    widget: Any,  # noqa: ANN401
) -> None:
    """Lane B's #988 blocking point: a run past file retention (no file, no header) still keeps
    its rows for a year, and erasing its actor blanks them."""
    a = world.a
    person = uuid.uuid4()  # this test's own actor: the module's other runs aren't counted
    old = await _new_run(world, a, dry_run=False, actor_id=person)
    await _process(world, a, old, _file("bad"))
    await _sql(world, "UPDATE import_runs SET header = NULL, file_id = NULL WHERE id = $1", old)
    assert (await _kept(world, old))[0]["problems"] != []
    totals = await _erase(world, a, person)
    assert totals["import_rows_blanked"] == 1
    assert (await _kept(world, old))[0]["problems"] == []


async def test_a_resume_never_skips_a_row_or_forgets_a_key(world: World, widget: Any) -> None:  # noqa: ANN401
    """Lane A's #988 review, points 1 and 2.

    The target stops after two rows while a duplicate further on was already refused: the
    resume mark stays at the last applied row (not the duplicate's), and after a crash the
    restarted run still refuses that duplicate of a row committed before the restart.
    """
    a = world.a
    before = await _counter(world, a)
    widget.per_call, widget.crash_after = 2, 3
    run_id = await _new_run(world, a, dry_run=False)
    data = [[f"K{i}", f"n{i}"] for i in range(6)] + [["K1", "again"]]  # rows 2-7, then row 8
    reader = ListReader(["Key", "Name"], data)
    with pytest.raises(RuntimeError, match="worker died"):
        await _process(world, a, run_id, reader)
    mid = await _run(world, a, run_id)
    assert mid["resume_after"] == 3  # rows 2 and 3, never the refused row 8
    assert await _counter(world, a) == before + 2
    widget.per_call = None
    await _process(world, a, run_id, reader)  # the worker again, with no keys in memory
    run = await _run(world, a, run_id)
    assert (run["status"], run["created_count"], run["failed_count"]) == ("done", 6, 1)
    assert await _counter(world, a) == before + 6
    kept = await _kept(world, run_id)
    assert [(k["row_number"], k["problems"][0]["code"]) for k in kept] == [
        (8, domain.DUPLICATE_IN_FILE)
    ]
    assert kept[0]["problems"][0]["params"] == {"row": 3}


async def test_rows_follow_the_targets_visibility_and_field_access(
    world: World,
    widget: Any,  # noqa: ANN401
) -> None:
    """Lane A's #988 review, point 1: below scope `all` a row whose record the reader can't see
    shows no record and no payload; every reader gets payloads narrowed by `review_for`."""
    from app.modules.identity_access import subject_for  # noqa: PLC0415 - this test only
    from app.modules.system.service import imports as service  # noqa: PLC0415

    a = world.a
    about = uuid.uuid4()
    widget.review_record = about
    # The requester's own run: they read it as its actor, below scope `all`.
    run_id = await _new_run(world, a, dry_run=True, actor_id=a.requester)
    await _process(world, a, run_id, _file("review"))
    database = await _db(world)
    try:
        async with database.tenant_session(TenantContext(a.tenant, a.requester)) as session:
            mine = await subject_for(session, a.tenant, a.requester)
            rows, _ = await service.rows_of(session, mine, run_id)
            assert [(r.record_id, r.review) for r in rows] == [(about, {"candidates": 2})]
            widget.hidden = frozenset({about})
            rows, _ = await service.rows_of(session, mine, run_id)
            assert [(r.record_id, r.review) for r in rows] == [(None, None)]
        async with database.tenant_session(TenantContext(a.tenant, a.admin)) as session:
            admin = await subject_for(session, a.tenant, a.admin)  # scope `all`: sees the record
            rows, _ = await service.rows_of(session, admin, run_id)
            assert [(r.record_id, r.review) for r in rows] == [(about, {"candidates": 2})]
    finally:
        await database.dispose()
    stored = await _kept(world, run_id)  # what was shown was never written back
    assert len(stored) == 1


async def test_only_the_runs_actor_may_start_it_for_real(world: World, widget: Any) -> None:  # noqa: ANN401
    """Lane A's #988 review, point 2: an overseer reads a checked run but can't set it going
    as its actor."""
    from app.core.errors import PermissionDenied  # noqa: PLC0415 - this test only
    from app.modules.identity_access import subject_for  # noqa: PLC0415
    from app.modules.system.service import imports as service  # noqa: PLC0415

    a = world.a
    run_id = await _new_run(world, a, dry_run=True, actor_id=a.tech_a)
    await _process(world, a, run_id, _file("one"))
    run = await _run(world, a, run_id)
    assert run["status"] == "checked"
    database = await _db(world)
    try:
        async with database.tenant_session(TenantContext(a.tenant, a.admin)) as session:
            admin = await subject_for(session, a.tenant, a.admin)
            assert (await service.get(session, admin, run_id)).id == run_id  # reads it
            with pytest.raises(PermissionDenied) as refused:
                await service.start_for_real(
                    session, admin, run_id, expected_version=run["version"]
                )
            assert refused.value.instance_code == service.NOT_YOURS
    finally:
        await database.dispose()
    assert (await _run(world, a, run_id))["status"] == "checked"


async def test_recent_filters_in_sql_and_pages_by_cursor(world: World, widget: Any) -> None:  # noqa: ANN401
    """Lane A's #988 review, point 3: a person's older own runs aren't lost behind newer runs
    of others, and the list pages without gaps or repeats."""
    from app.modules.identity_access import subject_for  # noqa: PLC0415 - this test only
    from app.modules.system.service import imports as service  # noqa: PLC0415

    a = world.a
    theirs = [await _new_run(world, a, dry_run=True, actor_id=a.requester) for _ in range(3)]
    others = [await _new_run(world, a, dry_run=True) for _ in range(5)]  # the admin's, newer
    database = await _db(world)
    try:
        async with database.tenant_session(TenantContext(a.tenant, a.requester)) as session:
            person = await subject_for(session, a.tenant, a.requester)
            seen: list[uuid.UUID] = []
            cursor: uuid.UUID | None = None
            pages = 0
            while True:
                page, cursor = await service.recent(session, person, before=cursor, limit=2)
                seen += [r.id for r in page]
                pages += 1
                if cursor is None:
                    break
            assert pages >= 2  # it paged
            assert set(theirs) <= set(seen)  # every one of their own, the older ones too
            assert not set(others) & set(seen)  # not theirs, and they don't oversee the target
            assert len(seen) == len(set(seen))  # no repeats across pages
        async with database.tenant_session(TenantContext(a.tenant, a.admin)) as session:
            admin = await subject_for(session, a.tenant, a.admin)
            page, _ = await service.recent(session, admin, limit=200)
            assert set(theirs) | set(others) <= {r.id for r in page}  # scope `all`: everyone's
    finally:
        await database.dispose()


async def test_a_non_replayable_run_that_dies_reads_again_from_row_one(
    world: World,
    widget: Any,  # noqa: ANN401
) -> None:
    """A REST pull can't resume after a row (ADR-061 §3): it reads again from row 1, its counts
    and its kept rows start again with it (kept once, never twice), and its match key is what
    stops a record being made twice (the target's upsert; lane A's I3 test with the REST reader)."""
    a = world.a
    before = await _counter(world, a)
    total = domain.BATCH + 30
    data = [["K0", "bad"]] + [[f"K{i}", f"n{i}"] for i in range(1, total)]
    widget.crash_after = domain.BATCH - 1  # the second batch's first row kills the worker
    run_id = await _new_run(world, a, dry_run=False)
    reader = ListReader(["Key", "Name"], data, replayable=False)
    with pytest.raises(RuntimeError, match="worker died"):
        await _process(world, a, run_id, reader)
    mid = await _run(world, a, run_id)
    assert (mid["resume_after"], mid["failed_count"]) == (domain.BATCH + 1, 1)
    assert [k["row_number"] for k in await _kept(world, run_id)] == [2]
    await _process(world, a, run_id, reader)  # the worker again: the read starts at row 1
    run = await _run(world, a, run_id)
    assert (run["status"], run["created_count"], run["failed_count"]) == ("done", total - 1, 1)
    assert [k["row_number"] for k in await _kept(world, run_id)] == [2]  # once, not twice
    # Row 1 onward again (this stand-in target has no upsert, so the first batch counts twice).
    assert await _counter(world, a) == before + (domain.BATCH - 1) + (total - 1)


async def test_a_non_replayable_restart_with_no_match_key_applies_nothing(
    world: World,
    widget: Any,  # noqa: ANN401
) -> None:
    """With no match key a second read would make every committed row again: the run fails
    with a labelled code instead, and nothing more is made."""
    a = world.a
    before = await _counter(world, a)
    widget.crash_after = domain.BATCH
    run_id = await _new_run(world, a, dry_run=False, match_key=None)
    reader = ListReader(
        ["Key", "Name"],
        [[f"K{i}", f"n{i}"] for i in range(domain.BATCH + 30)],
        replayable=False,
    )
    with pytest.raises(RuntimeError, match="worker died"):
        await _process(world, a, run_id, reader)
    await _process(world, a, run_id, reader)
    run = await _run(world, a, run_id)
    assert (run["status"], run["failure"]) == ("failed", runs.RESTART_NEEDS_MATCH_KEY)
    assert run["finished_at"] is not None
    assert await _counter(world, a) == before + domain.BATCH  # the first batch only


async def test_a_review_decided_before_a_non_replayable_restart_keeps_its_decision(
    world: World,
    widget: Any,  # noqa: ANN401
) -> None:
    """Lane A's #1075 review: a person decides a first-attempt review while the run is down; the
    restart clears the undecided rows only, so the decision, its decider and its record stay."""
    from app.modules.identity_access import subject_for  # noqa: PLC0415 - this test only
    from app.modules.system.service import imports as service  # noqa: PLC0415
    from app.shared.imports.domain import ImportDecision  # noqa: PLC0415

    a = world.a
    total = domain.BATCH + 30
    data = [["K0", "review"], ["K1", "bad"]] + [[f"K{i}", f"n{i}"] for i in range(2, total)]
    widget.crash_after = domain.BATCH - 2  # the second batch's first row kills the worker
    run_id = await _new_run(world, a, dry_run=False)
    reader = ListReader(["Key", "Name"], data, replayable=False)
    with pytest.raises(RuntimeError, match="worker died"):
        await _process(world, a, run_id, reader)
    database = await _db(world)
    try:
        async with database.tenant_session(TenantContext(a.tenant, a.admin)) as session:
            row = (
                await session.execute(
                    select(ImportRow).where(ImportRow.run_id == run_id, ImportRow.row_number == 2)
                )
            ).scalar_one()
            admin = await subject_for(session, a.tenant, a.admin)
            decided = await service.decide(
                session, admin, run_id, row.id, decision=ImportDecision.ACCEPT,
                merge_into=None, expected_version=row.version,
            )  # fmt: skip
            decided_id, record_id = decided.id, decided.record_id
    finally:
        await database.dispose()
    await _process(world, a, run_id, reader)  # the worker again: the read starts at row 1
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        kept = await conn.fetch(
            "SELECT id, row_number, outcome, state, decided_by, record_id FROM import_rows"
            " WHERE run_id = $1 ORDER BY row_number, state NULLS FIRST",
            run_id,
        )
    finally:
        await conn.close()
    assert (await _run(world, a, run_id))["status"] == "done"
    survivor = next(r for r in kept if r["id"] == decided_id)
    assert (survivor["state"], survivor["decided_by"], survivor["record_id"]) == (
        "accepted",
        a.admin,
        record_id,
    )
    # The failed row once; the re-read's own review of row 2 is new and open (this stand-in
    # target has no match-key lookup; a real one finds the accepted record and updates it).
    assert [(r["row_number"], r["outcome"], r["state"]) for r in kept] == [
        (2, "needs_review", "accepted"),
        (2, "needs_review", "open"),
        (3, "failed", None),
    ]


async def test_rows_of_an_unregistered_target_show_no_record_and_no_payload(
    world: World,
    widget: Any,  # noqa: ANN401 - the registered test target
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Lane B's #1147 follow-up: one reader for the list and a decision's answer, failing closed.

    With the target registered, the payload comes through its field access ("secret" dropped).
    A run whose target is no longer registered shows neither its record nor its payload, never
    the stored values, in the list and in the single-row reader alike.
    """
    from app.modules.identity_access import subject_for  # noqa: PLC0415 - this test only
    from app.modules.system.service import imports as service  # noqa: PLC0415

    del widget
    a = world.a
    run_id = await _new_run(world, a, dry_run=False)
    await _process(world, a, run_id, _file("review"))
    database = await _db(world)
    try:
        async with database.tenant_session(TenantContext(a.tenant, a.admin)) as session:
            admin = await subject_for(session, a.tenant, a.admin)
            shown, _ = await service.rows_of(session, admin, run_id)
            assert shown[0].review == {"candidates": 2}  # through review_for: no "secret"
            run = await service.get(session, admin, run_id)
            stored = (
                await session.execute(select(ImportRow).where(ImportRow.run_id == run_id))
            ).scalar_one()
            assert (await service.row_shown(session, admin, run, stored))[1] == {"candidates": 2}
            monkeypatch.setattr(service, "target", lambda code: None)  # noqa: ARG005 - unregistered
            closed, _ = await service.rows_of(session, admin, run_id)
            assert (closed[0].record_id, closed[0].review) == (None, None)
            assert await service.row_shown(session, admin, run, stored) == (None, None)
    finally:
        await database.dispose()
    # Reads never write: the table still holds the row's payload as the target made it.
    [kept] = await world.sql("SELECT review FROM import_rows WHERE run_id = $1", run_id)
    assert kept["review"] is not None
