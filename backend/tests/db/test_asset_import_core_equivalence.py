"""The assets target on the import core gives what the old asset import gives (ADR-061 §9).

Lane A's condition 2 (2026-12-16): the same file through the old `/assets/imports` job and
through the core's `assets.asset` target, for add, update, add_update, a tag clash, the asset
limit and the deferred writes (history), comparing outcomes AND the resulting rows and history,
not only the counts. Each path gets its own copy of the file's names (a prefix), so the two
runs never see each other's records; the prefix is taken out before comparing.

A duplicate key in one file is left out on purpose: the core refuses the later row
(`duplicate_in_file`, ADR-061 §4) where the old job applied it after the first.
"""

import json
import uuid
from collections.abc import Sequence
from typing import Any

import pytest

from app.core.tenancy import TenantContext
from app.modules.assets.domain.batch import COLUMNS, ImportKind
from app.shared.imports.domain import ImportActorType, ImportRunStatus
from app.shared.imports.models import ImportRun
from tests.db import test_incidents_api
from tests.db.test_asset_bulk_merge_import_api import _asset
from tests.db.test_asset_import_batches import _asset_limit, _checked, _run_for_real
from tests.db.test_assets_api import _product
from tests.db.test_import_core import ListReader, _db, _process
from tests.db.test_incidents_api import Org, World

pytestmark = pytest.mark.db
world = test_incidents_api.world  # the incident world fixture, reused

Outcome = tuple[tuple[int, int, int], list[tuple[int, str, str]]]


def _cells(line: str, prefix: str) -> list[str]:
    return [cell.replace("{P}", prefix) for cell in line.split(",")]


async def _setup(world: World, org: Org, prefix: str, pre: Sequence[dict[str, str]]) -> None:
    """The file's product, and any records it expects to find."""
    await _product(world, org, "laptop", f"EQ laptop {prefix}")
    for values in pre:
        await _asset(world, org, **{k: v.replace("{P}", prefix) for k, v in values.items()})


def _old_outcome(job: dict[str, Any]) -> Outcome:
    counts = (job["created_count"], job["updated_count"], job["failed_count"])
    return counts, sorted((p["row"], p["field"], p["code"]) for p in job["problems"])


async def _through_old(
    world: World, org: Org, lines: Sequence[str], prefix: str, mode: str
) -> tuple[Outcome, Outcome]:
    content = ("\n".join(",".join(_cells(line, prefix)) for line in lines) + "\n").encode()
    checked = await _checked(world, org, content, mode=mode)
    done = await _run_for_real(world, org, checked, org.admin)
    return _old_outcome(checked), _old_outcome(done)


async def _core_run(
    world: World, org: Org, mapping: list[str], mode: str, reader: ListReader, *, dry_run: bool
) -> Outcome:
    database = await _db(world)
    try:
        async with database.tenant_session(TenantContext(org.tenant, org.admin)) as session:
            run = ImportRun(
                tenant_id=org.tenant,
                target="assets.asset",
                actor_type=ImportActorType.USER.value,
                actor_id=org.admin,
                mode=mode,
                match_key="serial_number",
                mapping=mapping,
                dry_run=dry_run,
                status=ImportRunStatus.QUEUED.value,
            )
            session.add(run)
            await session.flush()
            run_id = run.id
    finally:
        await database.dispose()
    await _process(world, org, run_id, reader)
    found = await world.sql("SELECT * FROM import_runs WHERE id = $1", run_id)
    assert found[0]["status"] == ("checked" if dry_run else "done"), dict(found[0])
    kept = await world.sql(
        "SELECT row_number, problems FROM import_rows WHERE run_id = $1 AND outcome = 'failed'",
        run_id,
    )
    problems: list[tuple[int, str, str]] = []
    for row in kept:
        # asyncpg returns JSONB as text
        listed = (
            row["problems"] if isinstance(row["problems"], list) else json.loads(row["problems"])
        )
        problems += [(row["row_number"], p["field"], p["code"]) for p in listed]
    run_row = found[0]
    counts = (run_row["created_count"], run_row["updated_count"], run_row["failed_count"])
    return counts, sorted(problems)


async def _through_core(
    world: World, org: Org, lines: Sequence[str], prefix: str, mode: str
) -> tuple[Outcome, Outcome]:
    header = lines[0].split(",")
    mapping = [COLUMNS[ImportKind.ASSETS][h.strip().lower()] for h in header]
    reader = ListReader(header, [_cells(line, prefix) for line in lines[1:]])
    dry = await _core_run(world, org, mapping, mode, reader, dry_run=True)
    real = await _core_run(world, org, mapping, mode, reader, dry_run=False)
    return dry, real


async def _records(world: World, org: Org, prefix: str) -> list[tuple[Any, ...]]:
    """The file's assets as they ended (names and keys with the prefix taken out)."""
    rows = await world.sql(
        "SELECT a.name, a.serial_number, a.tag, p.name AS product, a.acquired_on, a.version,"
        " (SELECT array_agg(f.field || ':' || f.kind || ':' || f.source ORDER BY f.field,"
        "  f.kind, f.source) FROM field_changes f WHERE f.tenant_id = a.tenant_id"
        "  AND f.record_id = a.id) AS history"
        " FROM assets a JOIN asset_products p ON p.id = a.product_id"
        " WHERE a.tenant_id = $1 AND a.serial_number LIKE $2 ORDER BY a.serial_number",
        org.tenant,
        f"EQ-{prefix}-%",
    )

    def plain(value: Any) -> Any:  # noqa: ANN401 - a column's value
        return value.replace(prefix, "{P}") if isinstance(value, str) else value

    return [
        (
            plain(r["name"]),
            plain(r["serial_number"]),
            # An auto tag's number differs between the paths; whether one was given doesn't.
            plain(r["tag"]) if r["tag"] and prefix in r["tag"] else bool(r["tag"]),
            # A record made beforehand has its own product, named with a random suffix.
            plain(r["product"]) if prefix in r["product"] else r["product"].rsplit(" ", 1)[0],
            r["acquired_on"],
            r["version"],
            list(r["history"] or []),
        )
        for r in rows
    ]


async def _same(
    world: World,
    lines: Sequence[str],
    *,
    mode: str,
    pre: Sequence[dict[str, str]] = (),
    free: int | None = None,
) -> Outcome:
    """Run the file both ways and assert the same outcomes, rows and history."""
    a = world.a
    old_p, core_p = uuid.uuid4().hex[:8], uuid.uuid4().hex[:8]
    await _setup(world, a, old_p, pre)
    await _setup(world, a, core_p, pre)
    if free is None:
        old = await _through_old(world, a, lines, old_p, mode)
        core = await _through_core(world, a, lines, core_p, mode)
    else:
        async with _asset_limit(world, a, free):
            old = await _through_old(world, a, lines, old_p, mode)
        async with _asset_limit(world, a, free):
            core = await _through_core(world, a, lines, core_p, mode)
    assert core == old  # the dry run's and the real run's counts and per-row problems
    assert await _records(world, a, core_p) == await _records(world, a, old_p)
    return old[1]


async def test_add_creates_the_same_assets_and_refuses_the_same_rows(world: World) -> None:
    done = await _same(
        world,
        [
            "Name,Product,Serial number,Acquired on",
            "One,EQ laptop {P},EQ-{P}-1,2026-01-02",
            "Two,EQ laptop {P},EQ-{P}-2,not a date",
            "Three,No such product {P},EQ-{P}-3,",
            "Four,EQ laptop {P},EQ-{P}-4,",
        ],
        mode="add",
    )
    assert done[0] == (2, 0, 2)


async def test_update_changes_the_same_fields_and_refuses_a_missing_key(world: World) -> None:
    done = await _same(
        world,
        # Names carry the run's prefix like the serials: a bare "After" left by the old path's
        # run would be another asset's name, which the core holds for review (D-246).
        ["Name,Serial number", "After {P},EQ-{P}-U", "Ghost {P},EQ-{P}-NONE"],
        mode="update",
        pre=[{"name": "Before", "serial_number": "EQ-{P}-U"}],
    )
    assert done[0] == (0, 1, 1)


async def test_add_update_updates_and_adds_the_same(world: World) -> None:
    done = await _same(
        world,
        [
            "Name,Product,Serial number",
            "Renamed {P},EQ laptop {P},EQ-{P}-AU",
            "Brand new {P},EQ laptop {P},EQ-{P}-AU2",
        ],
        mode="add_update",
        pre=[{"name": "Was", "serial_number": "EQ-{P}-AU"}],
    )
    assert done[0] == (1, 1, 0)


async def test_a_tag_clash_is_refused_the_same(world: World) -> None:
    done = await _same(
        world,
        [
            "Name,Product,Serial number,Tag",
            "Clash,EQ laptop {P},EQ-{P}-T1,EQT-{P}",
            "Fine,EQ laptop {P},EQ-{P}-T2,EQT2-{P}",
        ],
        mode="add",
        pre=[{"name": "Holder", "serial_number": "EQ-{P}-T0", "tag": "EQT-{P}"}],
    )
    assert done[0] == (1, 0, 1)


async def test_the_asset_limit_stops_both_at_the_same_row(world: World) -> None:
    done = await _same(
        world,
        ["Name,Product,Serial number", *[f"L{n},EQ laptop {{P}},EQ-{{P}}-L{n}" for n in range(4)]],
        mode="add",
        free=2,
    )
    assert done[0] == (2, 0, 2)


async def test_the_dry_run_limit_holds_across_batches_the_same(world: World) -> None:
    """Lane A's #988 review: free=2 over a file longer than one batch. The dry run's slots live
    for the job (the target's Prepared holds its Lookups), so the second batch still knows."""
    from app.shared.imports.domain import BATCH  # noqa: PLC0415 - this test only

    rows = BATCH + 3
    done = await _same(
        world,
        [
            "Name,Product,Serial number",
            *[f"B{n},EQ laptop {{P}},EQ-{{P}}-B{n}" for n in range(rows)],
        ],
        mode="add",
        free=2,
    )
    assert done[0] == (2, 0, rows - 2)
