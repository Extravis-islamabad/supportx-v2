"""Folder pickup (D-248; ADR-059 "Folder pickup"). Real PostgreSQL, a real folder under tmp_path.

The folders are the test's own (pytest's tmp_path, never a shared or user folder) and the
organisations are the shared world's fresh ones (rule 5h). Covers the coordinator's plan review:
- a source names only a folder the operator listed for its tenant (never a path), and never
  holds a credential;
- a run claims the oldest new file in the transaction that starts it; no new file, no run;
- the same content under a new name is a duplicate, never imported again; a seen file is skipped
  without being read;
- the reader reads the claimed file again and refuses one that changed;
- the finish records the outcome, archives only when allowed, audits each file;
- two starts at once make one run; the table is isolated per tenant (rule 5a);
- a folder with more files waiting is due again at the next tick.
"""

import json
import os
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.config import PickupFolder, Settings
from app.core.tenancy import TenantContext
from app.modules.discovery.domain import pickup as rules
from app.modules.discovery.service import pickup, runs
from app.shared.files.infra.scanner import EICAR, FakeScanner, Verdict
from app.shared.imports import runs as core_runs
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_discovery_sources_api import (
    BASE,
    SECRET,
    _add,
    _asset_rights,
    _run_now,
    _set_secret,
    _source,
    key_ring,
)
from tests.db.test_incidents_api import Org, World, field_codes, problem

__all__ = ["key_ring", "module_world", "shared_world"]  # the fixtures, re-used

pytestmark = [pytest.mark.db, MODULE_LOOP]

FOLDER = {"folder": "EPM exports", "format": "csv"}
OLD = datetime.now(UTC) - timedelta(minutes=10)


def _csv(first: int, rows: int) -> bytes:
    lines = ["serial_number,name", *(f"PK-{i:05d},Laptop {i}" for i in range(first, first + rows))]
    return ("\n".join(lines) + "\n").encode()


@pytest.fixture
def folders(world: World, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """Two operator folders: tenant A's and tenant B's, under one root in tmp_path."""
    root = tmp_path / "pickup"
    paths = {"a": root / "bank" / "epm", "b": root / "other" / "epm"}
    for path in paths.values():
        path.mkdir(parents=True)
    base: Settings = world.app.state.settings
    settings = base.model_copy(
        update={
            "import_pickup_root": str(root),
            "import_pickup_folders": [
                PickupFolder(name="EPM exports", tenant=world.a.tenant, path="bank/epm"),
                PickupFolder(name="EPM exports", tenant=world.b.tenant, path="other/epm"),
                PickupFolder(name="Only B", tenant=world.b.tenant, path="other/only-b"),
            ],
        }
    )
    _use(monkeypatch, settings)
    return paths


_IN_USE: dict[str, Settings] = {}


def _use(monkeypatch: pytest.MonkeyPatch, settings: Settings) -> None:
    """The settings the claim, the reader and the finish read (the worker's, in production)."""
    _IN_USE["settings"] = settings
    monkeypatch.setattr(pickup, "get_settings", lambda: settings)
    monkeypatch.setattr(runs, "get_settings", lambda: settings)


@dataclass
class CountingScanner(FakeScanner):
    """The files module's fake, counting how many files it was asked to scan."""

    scanned: int = 0

    async def scan(self, data: AsyncIterator[bytes]) -> Verdict:
        """Counted, then the fake's verdict."""
        self.scanned += 1
        return await super().scan(data)


@pytest.fixture
def scanner() -> Iterator[CountingScanner]:
    fake = CountingScanner()
    runs.use_scanner(fake)
    yield fake
    runs.use_scanner(None)


def _drop(folder: Path, name: str, content: bytes) -> Path:
    path = folder / name
    path.write_bytes(content)
    stamp = OLD.timestamp()
    os.utime(path, (stamp, stamp))
    return path


async def _folder_source(
    world: World,
    org: Org,
    settings: dict[str, Any] | None = None,
    **fields: Any,  # noqa: ANN401 - JSON
) -> dict[str, Any]:
    return await _source(
        world, org, connector="folder", settings=FOLDER | (settings or {}), **fields
    )


async def _process(world: World, org: Org, run_id: str) -> dict[str, Any]:
    await core_runs.process(world.app.state.db, org.tenant, uuid.UUID(run_id), runs.read_source)
    found = await world.sql(
        "SELECT status, failure, dry_run, processed FROM import_runs"
        " WHERE tenant_id = $1 AND id = $2",
        org.tenant,
        uuid.UUID(run_id),
    )
    return dict(found[0])


async def _started(world: World, org: Org, row: dict[str, Any], *, dry_run: bool = False) -> str:
    """Run now: the API starts the run alone (it never touches the folder) and answers 202."""
    started = await world.call(
        "POST", f"{BASE}/{row['id']}/runs?dry_run={str(dry_run).lower()}", org, org.admin
    )
    assert started.status_code == 202, started.text
    assert started.json()["status"] == "queued"
    return str(started.json()["id"])


async def _scheduled(world: World, org: Org, row: dict[str, Any]) -> str:
    """The schedule's tick: it claims the next file and starts its run in one transaction."""
    await world.sql(
        "UPDATE import_sources SET schedule_minutes = 60, next_run_at = now() - interval '1 minute'"
        " WHERE tenant_id = $1 AND id = $2",
        org.tenant,
        uuid.UUID(row["id"]),
    )
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        assert await runs.queue_due(session, datetime.now(UTC)) == 1
    found = await world.sql(
        "SELECT id FROM import_runs WHERE tenant_id = $1 AND source_id = $2"
        " ORDER BY created_at DESC LIMIT 1",
        org.tenant,
        uuid.UUID(row["id"]),
    )
    return str(found[0]["id"])


async def _finish(world: World, org: Org, run_id: str, status: str) -> None:
    """What the consumer does when system.import_run.changed says the run ended."""
    envelope = SimpleNamespace(payload={"run_id": run_id, "status": status})
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        await pickup.finish(session, envelope)  # type: ignore[arg-type]  # payload is all it reads


async def _files(world: World, org: Org, row: dict[str, Any]) -> list[dict[str, Any]]:
    found = await world.call("GET", f"{BASE}/{row['id']}/pickup-files", org, org.admin)
    assert found.status_code == 200, found.text
    return list(found.json())


async def _audits(world: World, org: Org, row: dict[str, Any]) -> list[dict[str, Any]]:
    found = await world.sql(
        "SELECT details FROM audit_entries WHERE tenant_id = $1 AND action = $2"
        " AND object_id = $3 ORDER BY occurred_at, id",
        org.tenant,
        pickup.AUDIT_ACTION,
        str(row["id"]),
    )
    return [
        json.loads(r["details"]) if isinstance(r["details"], str) else dict(r["details"])
        for r in found
    ]


# --- the folder: names only, the tenant's own ---------------------------------------------------


async def test_a_tenant_sees_and_picks_only_its_own_folder_names(
    world: World, folders: dict[str, Path]
) -> None:
    a, b = world.a, world.b
    listed = await world.call("GET", f"{BASE}/pickup-folders", a, a.admin)
    assert listed.status_code == 200, listed.text
    assert listed.json() == {"names": ["EPM exports"]}  # never B's "Only B", never a path
    assert str(folders["a"]) not in listed.text
    assert (await world.call("GET", f"{BASE}/pickup-folders", b, b.admin)).json() == {
        "names": ["EPM exports", "Only B"]
    }
    await _folder_source(world, a)
    refused = await _add(world, a, connector="folder", settings=FOLDER | {"folder": "Only B"})
    assert refused.status_code == 422, refused.text
    assert field_codes(refused)["settings.folder"] == rules.FOLDER_NOT_OFFERED
    climbing = await _add(world, a, connector="folder", settings=FOLDER | {"folder": "../b"})
    assert field_codes(climbing)["settings.folder"] == rules.SETTING_INVALID


async def test_nothing_is_offered_when_the_operator_lists_no_folders(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = world.a
    monkeypatch.setattr(pickup, "get_settings", lambda: world.app.state.settings)
    assert (await world.call("GET", f"{BASE}/pickup-folders", a, a.admin)).json() == {"names": []}
    refused = await _add(world, a, connector="folder", settings=FOLDER)
    assert field_codes(refused)["settings.folder"] == rules.FOLDER_NOT_OFFERED


@pytest.mark.usefixtures("folders")
async def test_a_folder_source_never_holds_a_credential(world: World) -> None:
    a = world.a
    row = await _folder_source(world, a)
    refused = await _set_secret(world, a, row, SECRET)
    assert refused.status_code == 422, refused.text
    assert field_codes(refused)["secret_type"] == rules.NO_CREDENTIAL


# --- a run: claim, read, finish ------------------------------------------------------------------


async def test_a_run_imports_the_oldest_new_file_once_and_audits_it(
    world: World, folders: dict[str, Path], scanner: CountingScanner
) -> None:
    a = world.a
    row = await _folder_source(world, a)
    await _asset_rights(world, a, row)
    empty = await _process(world, a, await _started(world, a, row))
    assert (empty["status"], empty["failure"]) == ("failed", pickup.NO_FILE)

    _drop(folders["a"], "assets.csv", _csv(0, 3))
    run_id = await _started(world, a, row)
    assert await _files(world, a, row) == []  # the API never looked at the folder
    done = await _process(world, a, run_id)
    assert (done["status"], done["processed"]) == ("done", 3)
    assert scanner.scanned == 1
    files = await _files(world, a, row)
    assert [(f["name"], f["outcome"], f["run_id"]) for f in files] == [
        ("assets.csv", "claimed", run_id)
    ]
    await _finish(world, a, run_id, "done")
    await _finish(world, a, run_id, "done")  # a replayed event changes nothing
    (done,) = await _files(world, a, row)
    assert done["outcome"] == "imported"
    assert done["archived_at"] is None  # archive off by default: the file stays where it is
    assert (folders["a"] / "assets.csv").exists()
    (entry,) = await _audits(world, a, row)
    assert entry["name"] == "assets.csv"
    assert entry["outcome"] == "imported"
    assert entry["archived"] is False
    assert len(entry["sha256"]) == 64

    again = await _process(world, a, await _started(world, a, row))
    assert again["failure"] == pickup.NO_FILE  # the same file, unchanged: seen, not read again
    assert scanner.scanned == 1


async def test_the_same_content_under_a_new_name_is_a_duplicate_never_imported(
    world: World, folders: dict[str, Path], scanner: CountingScanner
) -> None:
    del scanner
    a = world.a
    row = await _folder_source(world, a)
    await _asset_rights(world, a, row)
    _drop(folders["a"], "monday.csv", _csv(100, 2))
    run_id = await _started(world, a, row)
    await _process(world, a, run_id)
    await _finish(world, a, run_id, "done")
    _drop(folders["a"], "tuesday.csv", _csv(100, 2))  # renamed copy
    refused = await _process(world, a, await _started(world, a, row))
    assert refused["failure"] == pickup.NO_FILE
    by_name = {f["name"]: f for f in await _files(world, a, row)}
    assert by_name["tuesday.csv"]["outcome"] == "duplicate"
    assert by_name["tuesday.csv"]["duplicate_of"] == by_name["monday.csv"]["id"]
    assert by_name["tuesday.csv"]["run_id"] is None
    assert [e["outcome"] for e in await _audits(world, a, row)] == ["imported", "duplicate"]


async def test_a_file_changed_after_its_claim_fails_the_run_and_is_never_half_read(
    world: World, folders: dict[str, Path], scanner: CountingScanner
) -> None:
    del scanner
    a = world.a
    row = await _folder_source(world, a)
    path = _drop(folders["a"], "assets.csv", _csv(200, 2))
    run_id = await _scheduled(world, a, row)  # the schedule claims when it starts the run
    _drop(folders["a"], "assets.csv", _csv(300, 5))  # replaced before the worker read it
    assert path.exists()
    result = await _process(world, a, run_id)
    assert (result["status"], result["failure"]) == ("failed", pickup.CHANGED)
    await _finish(world, a, run_id, "failed")
    (file,) = await _files(world, a, row)
    assert (file["outcome"], file["code"]) == ("failed", pickup.CHANGED)


async def test_an_infected_file_fails_and_is_never_read_again(
    world: World, folders: dict[str, Path], scanner: CountingScanner
) -> None:
    a = world.a
    row = await _folder_source(world, a)
    _drop(folders["a"], "assets.csv", b"serial_number,name\n" + EICAR + b",x\n")
    run_id = await _started(world, a, row)
    result = await _process(world, a, run_id)
    assert (result["status"], result["failure"]) == ("failed", "import_file_drop_infected")
    await _finish(world, a, run_id, "failed")
    again = await _process(world, a, await _started(world, a, row))
    assert again["failure"] == pickup.NO_FILE
    assert scanner.scanned == 1


async def test_a_dry_run_never_uses_the_file_up(
    world: World, folders: dict[str, Path], scanner: CountingScanner
) -> None:
    del scanner
    a = world.a
    row = await _folder_source(world, a)
    await _asset_rights(world, a, row)
    _drop(folders["a"], "assets.csv", _csv(400, 2))
    dry = await _started(world, a, row, dry_run=True)
    assert (await _process(world, a, dry))["status"] == "checked"
    await _finish(world, a, dry, "checked")
    # "checked" holds no claim: the same content as a fresh export (a new name) is importable,
    # never a duplicate of the dry run's file.
    _drop(folders["a"], "assets-2.csv", _csv(400, 2))
    real = await _process(world, a, await _started(world, a, row))
    assert real["status"] == "done"
    outcomes = sorted(f["outcome"] for f in await _files(world, a, row))
    assert outcomes == ["checked", "claimed"]


async def test_archive_moves_an_imported_file_and_never_deletes(
    world: World,
    folders: dict[str, Path],
    scanner: CountingScanner,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    del scanner
    a = world.a
    _use(monkeypatch, _IN_USE["settings"].model_copy(update={"import_pickup_archive": True}))
    row = await _folder_source(world, a)
    await _asset_rights(world, a, row)
    _drop(folders["a"], "assets.csv", _csv(500, 2))
    run_id = await _started(world, a, row)
    await _process(world, a, run_id)
    await _finish(world, a, run_id, "done")
    (file,) = await _files(world, a, row)
    assert file["archived_at"] is not None
    assert not (folders["a"] / "assets.csv").exists()
    archived = list((folders["a"] / ".archive").glob("*/assets.csv"))
    assert len(archived) == 1
    assert archived[0].read_bytes() == _csv(500, 2)


# --- races, the cap, the schedule, isolation ------------------------------------------------------


async def test_two_starts_at_once_make_one_run(world: World, folders: dict[str, Path]) -> None:
    import asyncio  # noqa: PLC0415 - only this test races

    a = world.a
    row = await _folder_source(world, a)
    _drop(folders["a"], "one.csv", _csv(600, 1))
    _drop(folders["a"], "two.csv", _csv(700, 1))
    first, second = await asyncio.gather(_run_now(world, a, row), _run_now(world, a, row))
    codes = sorted([first.status_code, second.status_code])
    assert codes == [202, 409], (first.text, second.text)
    won = first if first.status_code == 202 else second
    assert problem(second if won is first else first)[1] == "import_source_busy"
    await _process(world, a, str(won.json()["id"]))
    claimed = [f for f in await _files(world, a, row) if f["outcome"] == "claimed"]
    assert len(claimed) == 1  # one run, one file


async def test_a_folder_with_more_files_is_due_again_at_the_next_tick(
    world: World, folders: dict[str, Path]
) -> None:
    a = world.a
    row = await _folder_source(world, a)
    _drop(folders["a"], "one.csv", _csv(800, 1))
    _drop(folders["a"], "two.csv", _csv(900, 1))
    before = datetime.now(UTC)
    await _scheduled(world, a, row)
    due = await world.sql(
        "SELECT next_run_at FROM import_sources WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(row["id"]),
    )
    assert before < due[0]["next_run_at"] <= datetime.now(UTC) + runs.FOLDER_AGAIN
    assert due[0]["next_run_at"] < before + timedelta(minutes=5)  # not the hourly schedule
    (claimed,) = await _files(world, a, row)
    assert claimed["name"] == "one.csv"  # the oldest first (then by name)


async def test_tenant_b_neither_sees_nor_writes_tenant_as_files(
    world: World, folders: dict[str, Path]
) -> None:
    a, b = world.a, world.b
    row = await _folder_source(world, a)
    _drop(folders["a"], "assets.csv", _csv(1000, 1))
    await _scheduled(world, a, row)
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        seen = await session.execute(
            text("SELECT count(*) FROM import_pickup_files WHERE tenant_id = :a"),
            {"a": a.tenant},
        )
        assert seen.scalar_one() == 0
    with pytest.raises(DBAPIError):
        async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
            await session.execute(
                text(
                    "INSERT INTO import_pickup_files (tenant_id, id, source_id, name, size,"
                    " mtime, sha256, outcome) VALUES (:t, :i, :s, 'x.csv', 1, now(), :h,"
                    " 'claimed')"
                ),
                {"t": a.tenant, "i": uuid.uuid4(), "s": uuid.UUID(row["id"]), "h": "0" * 64},
            )
    other = await world.call("GET", f"{BASE}/{row['id']}/pickup-files", b, b.admin)
    assert other.status_code == 404
