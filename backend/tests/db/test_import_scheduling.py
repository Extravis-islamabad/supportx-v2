"""Scheduled runs (ADR-061 §6, §7; lane A's I1 asks): start, one at a time per source, the
worker's dispatch by source kind, a reader's refusal, read-only, a service identity's rows, and a
source's run history. A real database (the shared module world of the import core's tests).
"""

import json
import uuid
from collections.abc import AsyncIterator, Sequence
from typing import Any

import pytest
from sqlalchemy import text

from app.core.errors import NotFound, ValidationFailed
from app.core.tenancy import TenantContext
from app.modules import identity_access
from app.modules.system.service import imports as system_imports
from app.shared.imports import domain, scheduling
from app.shared.imports.domain import ImportOutcome, ImportRunMode, ImportRunStatus
from app.shared.imports.models import ImportRun
from app.shared.imports.ports import (
    ImportActor,
    Problem,
    RowInput,
    RowResult,
    RunContext,
    register_target,
    unregister_target,
)
from app.shared.tenants import PausedCategory, TenantTurn
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_import_core import CODE, ListReader, WidgetTarget, _db, _run, widget
from tests.db.test_incidents_api import Org, World

pytestmark = MODULE_LOOP

__all__ = ["module_world", "shared_world", "widget"]  # the fixtures, re-used

KIND = "tests.source"


async def _start(world: World, org: Org, source: uuid.UUID, **over: Any) -> uuid.UUID:  # noqa: ANN401
    database = await _db(world)
    try:
        async with database.tenant_session(TenantContext(org.tenant)) as session:
            values: dict[str, Any] = {
                "tenant_id": org.tenant,
                "target_code": CODE,
                "mode": ImportRunMode.ADD_UPDATE,
                "match_key": "key",
                "mapping": ["key", "name"],
                "source_kind": KIND,
                "source_id": source,
                "scope": {"site": "head office"},
                "actor_id": org.admin,
                **over,
            }
            run = await scheduling.start_scheduled(session, **values)
            return run.id
    finally:
        await database.dispose()


def _reader(rows: list[list[str]]) -> Any:  # noqa: ANN401 - a ReaderFor
    async def read(session: Any, run: Any) -> ListReader:  # noqa: ANN401, ARG001
        return ListReader(["Key", "Name"], rows)

    return read


async def _tick(world: World, org: Org, monkeypatch: pytest.MonkeyPatch, *, writable: bool) -> None:
    """One worker tick for this tenant only (the licence and the upload reader stood in)."""

    async def one_tenant(*_: Any, **__: Any) -> AsyncIterator[TenantTurn]:  # noqa: ANN401
        yield TenantTurn(
            org.tenant,
            writable=writable,
            state=None if writable else "read_only",
            reason=None,
            category=next(iter(PausedCategory)),
        )

    async def licensed(*_: Any) -> bool:  # noqa: ANN401
        return True

    monkeypatch.setattr(system_imports, "each_tenant", one_tenant)
    monkeypatch.setattr("app.modules.system.service.imports.licensing.has_feature", licensed)
    monkeypatch.setattr(system_imports, "reader_for_uploads", lambda _services: _reader([]))
    monkeypatch.setattr("app.modules.system.service.imports.file_jobs.services", lambda: None)
    database = await _db(world)
    try:
        await system_imports.run_imports(database, None)  # type: ignore[arg-type]  # settings: unused by the job
    finally:
        await database.dispose()


async def test_a_scheduled_run_starts_as_the_sources_identity_once_at_a_time(
    world: World,
    widget: Any,  # noqa: ANN401, ARG001 - the fixture registers the target
) -> None:
    a = world.a
    source = uuid.uuid4()
    run_id = await _start(world, a, source)
    run = await _run(world, a, run_id)
    assert (run["trigger"], run["actor_type"], run["source_kind"]) == ("scheduled", "system", KIND)
    scope = json.loads(run["scope"])  # asyncpg hands JSONB back as text
    assert (run["status"], run["dry_run"], scope) == ("queued", False, {"site": "head office"})
    with pytest.raises(scheduling.ImportSourceBusy) as busy:
        await _start(world, a, source)
    assert busy.value.code == domain.SOURCE_BUSY == "import_source_busy"
    # Another source is not busy.
    await _start(world, a, uuid.uuid4())


async def test_two_starts_that_race_give_one_run_and_one_busy(
    world: World,
    widget: Any,  # noqa: ANN401, ARG001 - the fixture registers the target
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The pre-check missed (both checked at once): the unique index is the backstop."""
    a = world.a
    source = uuid.uuid4()
    await _start(world, a, source)

    async def not_busy(*_: Any) -> bool:  # noqa: ANN401
        return False

    monkeypatch.setattr(scheduling, "_busy", not_busy)
    with pytest.raises(scheduling.ImportSourceBusy):
        await _start(world, a, source)


async def test_an_unknown_target_or_a_bad_mapping_is_refused_as_an_upload(
    world: World,
    widget: Any,  # noqa: ANN401, ARG001 - the fixture registers the target
) -> None:
    a = world.a
    with pytest.raises(NotFound):
        await _start(world, a, uuid.uuid4(), target_code="tests.nothing")
    with pytest.raises(ValidationFailed):
        await _start(world, a, uuid.uuid4(), mapping=["key", "nope"])


async def test_the_worker_reads_each_run_through_its_kinds_reader(
    world: World,
    widget: Any,  # noqa: ANN401
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    a = world.a
    scheduling.register_reader(KIND, _reader([["k1", "one"], ["k2", "two"]]))
    try:
        run_id = await _start(world, a, uuid.uuid4())
        await _tick(world, a, monkeypatch, writable=True)
        run = await _run(world, a, run_id)
        assert run["status"] == ImportRunStatus.DONE.value, run
        assert widget.applied == 2
    finally:
        scheduling.unregister_reader(KIND)


async def test_a_kind_with_no_reader_fails_labelled(
    world: World,
    widget: Any,  # noqa: ANN401, ARG001 - the fixture registers the target
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    a = world.a
    run_id = await _start(world, a, uuid.uuid4(), source_kind="tests.unregistered")
    await _tick(world, a, monkeypatch, writable=True)
    run = await _run(world, a, run_id)
    assert (run["status"], run["failure"]) == ("failed", "import_reader_missing")


async def test_a_reader_that_refuses_fails_the_run_with_its_code_and_applies_nothing(
    world: World,
    widget: Any,  # noqa: ANN401
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Lane A's I1: the source's identity disabled since the start, found at read time."""
    a = world.a

    async def refusing(session: Any, run: Any) -> ListReader:  # noqa: ANN401, ARG001
        code = "import_identity_inactive"
        raise domain.ReaderRefused(code)

    scheduling.register_reader(KIND, refusing)
    try:
        before = widget.applied
        run_id = await _start(world, a, uuid.uuid4())
        await _tick(world, a, monkeypatch, writable=True)
        run = await _run(world, a, run_id)
        assert (run["status"], run["failure"]) == ("failed", "import_identity_inactive")
        assert widget.applied == before
    finally:
        scheduling.unregister_reader(KIND)


async def test_read_only_skips_a_scheduled_run_and_refuses_a_persons(
    world: World,
    widget: Any,  # noqa: ANN401, ARG001 - the fixture registers the target
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ADR-061 §7: a scheduled run waits for the tenant to be writable; a person's is told."""
    a = world.a
    scheduled = await _start(world, a, uuid.uuid4())
    database = await _db(world)
    try:
        async with database.tenant_session(TenantContext(a.tenant, a.admin)) as session:
            manual = ImportRun(
                tenant_id=a.tenant,
                target=CODE,
                actor_type="user",
                actor_id=a.admin,
                mode="add_update",
                match_key="key",
                mapping=["key", "name"],
                dry_run=True,
                status=ImportRunStatus.QUEUED.value,
            )
            session.add(manual)
            await session.flush()
            manual_id = manual.id
    finally:
        await database.dispose()
    await _tick(world, a, monkeypatch, writable=False)
    assert (await _run(world, a, scheduled))["status"] == "queued"
    refused = await _run(world, a, manual_id)
    assert refused["status"] == "failed"
    assert refused["failure"]


class _AsActorTarget(WidgetTarget):
    """Checks each row with the run's actor's own Subject, and notes who the session runs as."""

    code = "tests.as_actor"
    seen_user: str | None = None

    async def apply(
        self,
        session: Any,  # noqa: ANN401 - AsyncSession
        actor: ImportActor,
        context: RunContext,
        prepared: Any,  # noqa: ANN401
        rows: Sequence[RowInput],
    ) -> Sequence[RowResult]:
        self.seen_user = await session.scalar(text("SELECT current_setting('app.user_id', true)"))
        subject = await identity_access.subject_for(session, actor.tenant_id, actor.actor_id)
        if not subject.holds(self.permission):
            return [
                RowResult(
                    r.number, ImportOutcome.FAILED, problems=(Problem("row", "permission_denied"),)
                )
                for r in rows
            ]
        return await super().apply(session, actor, context, prepared, rows)


async def test_a_service_identity_acts_as_itself_and_without_rights_rows_fail_never_an_error(
    world: World,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Lane B's run-as rule (lane A's point 5): the run's session is the service identity's, and
    a target checking its Subject (no roles given) refuses each row, labelled, not a 500."""
    a = world.a
    database = await _db(world)
    try:
        async with database.tenant_session(TenantContext(a.tenant, a.admin)) as session:
            identity = await identity_access.create_service_identity(session, name="Test source")
    finally:
        await database.dispose()
    as_actor = _AsActorTarget()
    register_target(as_actor)
    scheduling.register_reader(KIND, _reader([["k1", "one"], ["k2", "two"]]))
    try:
        run_id = await _start(world, a, uuid.uuid4(), target_code=as_actor.code, actor_id=identity)
        await _tick(world, a, monkeypatch, writable=True)
        run = await _run(world, a, run_id)
        assert run["status"] == ImportRunStatus.DONE.value, run
        assert run["failure"] is None
        assert (run["failed_count"], run["created_count"]) == (2, 0), run
        assert as_actor.seen_user == str(identity)  # it ran as the identity, not as nobody
    finally:
        scheduling.unregister_reader(KIND)
        unregister_target(as_actor.code)


async def test_a_sources_runs_newest_first_and_only_its_own(
    world: World,
    widget: Any,  # noqa: ANN401, ARG001 - the fixture registers the target
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    a = world.a
    source, other = uuid.uuid4(), uuid.uuid4()
    scheduling.register_reader(KIND, _reader([]))
    try:
        made = []
        for _ in range(3):  # one at a time: each finishes before the next starts
            made.append(await _start(world, a, source))
            await _tick(world, a, monkeypatch, writable=True)
        await _start(world, a, other)
    finally:
        scheduling.unregister_reader(KIND)
    database = await _db(world)
    try:
        async with database.tenant_session(TenantContext(a.tenant, a.admin)) as session:
            page, more = await scheduling.runs_of_source(session, source, limit=2)
            assert [r.id for r in page] == [made[2], made[1]]
            assert more == made[1]
            rest, done = await scheduling.runs_of_source(session, source, before=more)
            assert [r.id for r in rest] == [made[0]]
            assert done is None
    finally:
        await database.dispose()
