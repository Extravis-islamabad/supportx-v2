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
                    RowResult(row.number, ImportOutcome.NEEDS_REVIEW, review={"candidates": 2})
                )
                continue
            if self.crash_after is not None and self.applied >= self.crash_after:
                self.crash_after = None
                raise RuntimeError(DIED)
            await next_display_id(session, "TST")
            self.applied += 1
            found.append(RowResult(row.number, ImportOutcome.CREATED, record_id=uuid.uuid4()))
        return found

    async def resolve(self, *_: Any, **__: Any) -> RowResult:  # noqa: ANN401
        raise NotImplementedError

    async def visible(self, *_: Any) -> Sequence[bool]:  # noqa: ANN401
        return []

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
