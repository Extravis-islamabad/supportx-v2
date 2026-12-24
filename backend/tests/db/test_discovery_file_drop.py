"""A file drop source (WP-065 I2; ADR-059 on ADR-061). Real PostgreSQL, no real network.

The fetch is replaced by the file's bytes (the guarded client's own tests cover the network);
the scanner is the files module's fake. Two new organisations per test (rule 5h). Covers lane
B's I2 conditions and lane C's for cancel_source_runs:
- settings: a closed list, values bounded, a query string refused (conditions 3, 4);
- a new address origin forgets the credential, a path change keeps it (condition 1);
- a run reads the drop as the source's identity; a scanner outage or an infected file fails it,
  labelled, nothing applied (condition 6);
- a source removed mid-run stops between batches; a queued run never reads; tenant B is never
  touched; asking twice asks nothing (condition 7, lane C's 2-3 and nit);
- two starts at once make one run (condition 7).
"""

import asyncio
import uuid
from collections.abc import AsyncIterator, Iterator
from typing import Any

import httpx
import pytest

from app.core.tenancy import TenantContext
from app.modules.discovery.domain import file_drop as drop_rules
from app.modules.discovery.infra import file_drop
from app.modules.discovery.service import runs, sources
from app.shared.files.infra.scanner import EICAR, FakeScanner
from app.shared.imports import domain as core
from app.shared.imports import runs as core_runs
from app.shared.imports import scheduling
from app.shared.imports.models import ImportRun
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_assets_api import _product
from tests.db.test_discovery_sources_api import (
    BASE,
    SECRET,
    _asset_rights,
    _run_now,
    _set_secret,
    _source,
    key_ring,
)
from tests.db.test_incidents_api import Org, World, field_codes, problem

__all__ = ["key_ring", "module_world", "shared_world"]  # the fixtures, re-used

pytestmark = [pytest.mark.db, MODULE_LOOP]

URL = "https://epm.example.com/export/assets.csv"
DROP = {"url": URL, "format": "csv"}


def _csv(rows: int) -> bytes:
    lines = ["serial_number,name", *(f"SN-{i:05d},Laptop {i}" for i in range(rows))]
    return ("\n".join(lines) + "\n").encode()


@pytest.fixture
def scanner() -> Iterator[FakeScanner]:
    fake = FakeScanner()
    runs.use_scanner(fake)
    yield fake
    runs.use_scanner(None)


@pytest.fixture(autouse=True)
def worker_settings(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """The reader reads the worker's settings: here, the app's (with the test key ring)."""
    monkeypatch.setattr(runs, "get_settings", lambda: world.app.state.settings)


@pytest.fixture
def served(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """What the "server" answers; records what the reader asked for."""
    state: dict[str, Any] = {"body": _csv(3), "asked": []}

    async def fetch(url: str, **kwargs: Any) -> bytes:  # noqa: ANN401 - the reader's own kwargs
        state["asked"].append({"url": url, **kwargs})
        return bytes(state["body"])

    monkeypatch.setattr(file_drop, "fetch", fetch)
    return state


async def _drop(world: World, org: Org, **settings: Any) -> dict[str, Any]:  # noqa: ANN401 - JSON
    return await _source(world, org, connector="file_drop", settings=DROP | settings)


_EDITABLE = (
    "name", "connector", "target", "mode", "match_key", "mapping", "scope", "settings",
    "schedule_minutes", "enabled",
)  # fmt: skip


async def _put(world: World, org: Org, row: dict[str, Any], **body: Any) -> httpx.Response:  # noqa: ANN401 - JSON
    """A full replace (the API's PUT): the row as read, with `body` over it."""
    whole = {k: row[k] for k in _EDITABLE if k in row} | body
    return await world.call(
        "PUT", f"{BASE}/{row['id']}", org, org.admin, json=whole,
        headers={"If-Match": f'"{row["version"]}"'},
    )  # fmt: skip


async def _process(
    world: World, org: Org, run_id: str, reader: core_runs.ReaderFor = runs.read_source
) -> dict[str, Any]:
    await core_runs.process(world.app.state.db, org.tenant, uuid.UUID(run_id), reader)
    found = await world.sql(
        "SELECT status, failure, processed, resume_after, cancel_requested, version"
        " FROM import_runs WHERE tenant_id = $1 AND id = $2",
        org.tenant,
        uuid.UUID(run_id),
    )
    return dict(found[0])


async def _dry_run(world: World, org: Org, row: dict[str, Any]) -> str:
    started = await world.call("POST", f"{BASE}/{row['id']}/runs?dry_run=true", org, org.admin)
    assert started.status_code == 202, started.text
    return str(started.json()["id"])


# --- settings (conditions 3, 4) -----------------------------------------------------------------


async def test_a_drops_settings_are_a_closed_list_with_bounded_values(world: World) -> None:
    a = world.a
    row = await _drop(world, a, header_row=2, encoding="windows-1256")
    assert row["settings"] == DROP | {"header_row": 2, "encoding": "windows-1256"}
    cases = [
        ({"format": "csv"}, "settings.url"),
        (DROP | {"header_row": 0}, "settings.header_row"),
        (DROP | {"encoding": "utf-16"}, "settings.encoding"),
        (DROP | {"url": "http://epm.example.com/a.csv"}, "settings.url"),
        (DROP | {"url": "https://u:p@epm.example.com/a.csv"}, "settings.url"),
        (DROP | {"sheet": "Assets"}, "settings"),
        (DROP | {"headers": {"Authorization": "Bearer x"}}, "settings"),
    ]
    for settings, field in cases:
        refused = await world.call(
            "POST", BASE, a, a.admin,
            json={**{k: v for k, v in row.items() if k in ("target", "mode", "match_key",
                  "mapping")}, "name": f"Drop {uuid.uuid4().hex[:6]}",
                  "connector": "file_drop", "settings": settings},
            headers={"Idempotency-Key": uuid.uuid4().hex},
        )  # fmt: skip
        assert refused.status_code == 422, (settings, refused.text)
        assert field in field_codes(refused), (settings, field_codes(refused))


async def test_a_query_string_is_refused_never_stored(world: World) -> None:
    a = world.a
    row = await _drop(world, a)
    signed = await _put(world, a, row, settings=DROP | {"url": URL + "?sig=s3cr3t"})
    assert signed.status_code == 422, signed.text
    assert field_codes(signed)["settings.url"] == drop_rules.URL_QUERY_NOT_ALLOWED
    stored = await world.sql(
        "SELECT settings::text AS s FROM import_sources WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(row["id"]),
    )
    assert "s3cr3t" not in stored[0]["s"]


# --- the credential follows the origin (condition 1) --------------------------------------------


async def test_a_new_origin_forgets_the_credential_and_a_new_path_keeps_it(world: World) -> None:
    a = world.a
    row = await _drop(world, a)
    assert (await _set_secret(world, a, row, SECRET)).status_code == 200
    row = (await world.call("GET", f"{BASE}/{row['id']}", a, a.admin)).json()
    moved_path = await _put(world, a, row, settings=DROP | {"url": URL.replace("assets", "all")})
    assert moved_path.status_code == 200, moved_path.text
    assert moved_path.json()["has_credential"] is True
    row = moved_path.json()
    re_pointed = await _put(
        world, a, row, settings=DROP | {"url": "https://collector.example.net/assets.csv"}
    )
    assert re_pointed.status_code == 200, re_pointed.text
    assert re_pointed.json()["has_credential"] is False
    shown = await world.call("GET", f"{BASE}/{row['id']}/credential", a, a.admin)
    assert problem(shown)[:2] == (404, "import_source_no_credential")
    history = await world.sql(
        "SELECT field, old_value::text AS o, new_value::text AS n FROM field_changes"
        " WHERE tenant_id = $1 AND record_id = $2",
        a.tenant,
        uuid.UUID(row["id"]),
    )
    # A JSONB null reads back as the text 'null' (history keeps JSON values).
    cleared = [h for h in history if h["field"] == "credential" and h["n"] in (None, "null")]
    assert cleared, history  # recorded by state only
    assert not any(SECRET in f"{h['o']} {h['n']}" for h in history)


# --- a run (condition 6) -------------------------------------------------------------------------


async def test_a_drop_is_read_as_the_source_and_checked(
    world: World, served: dict[str, Any], scanner: FakeScanner
) -> None:
    del scanner
    a = world.a
    row = await _drop(world, a)
    assert (await _set_secret(world, a, row, SECRET)).status_code == 200
    done = await _process(world, a, await _dry_run(world, a, row))
    assert (done["status"], done["failure"], done["processed"]) == ("checked", None, 3)
    asked = served["asked"][0]
    assert asked["url"] == URL
    assert asked["credential"] == file_drop.Credential("api_token", SECRET)
    assert asked["tenant_id"] == a.tenant
    assert asked["max_bytes"] <= 5 << 20  # the import's own file limit, never more


@pytest.mark.parametrize(
    ("body", "down", "code"),
    [
        (EICAR, False, file_drop.INFECTED),
        (b"serial_number,name\nS1,x\n", True, file_drop.SCANNER_UNAVAILABLE),
        ("serial_number,name\nS1,\xff\n".encode("latin-1"), False, file_drop.ENCODING),
    ],
)
async def test_a_bad_drop_fails_labelled_and_reads_nothing(
    world: World,
    served: dict[str, Any],
    scanner: FakeScanner,
    body: bytes,
    down: bool,
    code: str,
) -> None:
    a = world.a
    served["body"] = body
    scanner.down = down
    row = await _drop(world, a)
    done = await _process(world, a, await _dry_run(world, a, row))
    assert (done["status"], done["failure"], done["processed"]) == ("failed", code, 0)


async def test_two_starts_at_once_make_one_run(world: World) -> None:
    a = world.a
    row = await _drop(world, a)
    both = await asyncio.gather(_run_now(world, a, row), _run_now(world, a, row))
    assert sorted(r.status_code for r in both) == [202, 409]
    assert problem(next(r for r in both if r.status_code == 409))[1] == "import_source_busy"


# --- a removed source's runs stop (condition 7; lane C's conditions) -----------------------------


async def test_a_source_removed_mid_run_stops_between_batches(
    world: World, served: dict[str, Any], scanner: FakeScanner
) -> None:
    del scanner
    a = world.a
    served["body"] = _csv(core.BATCH * 2 + 50)
    row = await _drop(world, a)
    run_id = await _dry_run(world, a, row)
    first_batch_last_row = core.BATCH + 1  # the header is row 1

    async def removing(session: Any, run: ImportRun) -> core.RowReader:  # noqa: ANN401 - the core's session
        reader = await runs.read_source(session, run)

        class _Removing:
            replayable = reader.replayable

            def header(self) -> Any:  # noqa: ANN401 - the reader's own
                return reader.header()

            async def rows(self) -> AsyncIterator[core.SourceRow]:
                async for found in reader.rows():
                    if found.number == first_batch_last_row + 2:  # the first batch committed
                        async with world.app.state.db.tenant_session(
                            TenantContext(a.tenant)
                        ) as other:
                            await sources.remove_source(
                                other, uuid.UUID(row["id"]), expected_version=row["version"]
                            )
                    yield found

        return _Removing()

    done = await _process(world, a, run_id, removing)
    assert done["status"] == "cancelled"
    assert done["processed"] == core.BATCH  # nothing after the first batch
    assert done["resume_after"] == first_batch_last_row
    assert done["cancel_requested"] is True


async def test_a_queued_run_of_a_removed_source_never_reads(
    world: World, served: dict[str, Any], scanner: FakeScanner
) -> None:
    del scanner
    a = world.a
    row = await _drop(world, a)
    run_id = await _dry_run(world, a, row)
    before = await world.sql(
        "SELECT version FROM import_runs WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(run_id),
    )
    gone = await world.call(
        "DELETE", f"{BASE}/{row['id']}", a, a.admin, headers={"If-Match": f'"{row["version"]}"'}
    )
    assert gone.status_code == 204, gone.text
    asked = await world.sql(
        "SELECT version, cancel_requested FROM import_runs WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(run_id),
    )
    assert asked[0]["cancel_requested"] is True
    assert asked[0]["version"] == before[0]["version"] + 1  # asked once, bumped once
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        again = await scheduling.cancel_source_runs(session, uuid.UUID(row["id"]))
    assert again == 0  # already asked: not bumped again
    done = await _process(world, a, run_id)
    # Cancelled, not failed: the core checks the request before it opens the reader (lane C).
    assert (done["status"], done["failure"]) == ("cancelled", None)
    assert done["processed"] == 0
    assert served["asked"] == []  # never fetched


async def test_tenant_b_runs_are_never_asked(world: World) -> None:
    a, b = world.a, world.b
    theirs = await _drop(world, b)
    run_id = await _dry_run(world, b, theirs)
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        asked = await scheduling.cancel_source_runs(session, uuid.UUID(theirs["id"]))
        assert asked == 0
        asked = await scheduling.cancel_source_runs(
            session, uuid.UUID(theirs["id"]), tenant_id=b.tenant
        )
        assert asked == 0  # RLS: A's session reaches none of B's rows, even naming B
    found = await world.sql(
        "SELECT cancel_requested FROM import_runs WHERE tenant_id = $1 AND id = $2",
        b.tenant,
        uuid.UUID(run_id),
    )
    assert found[0]["cancel_requested"] is False


async def test_a_credential_that_cannot_be_read_fails_the_run_never_fetches_without_it(
    world: World, served: dict[str, Any], scanner: FakeScanner, monkeypatch: pytest.MonkeyPatch
) -> None:
    del scanner
    a = world.a
    row = await _drop(world, a)
    assert (await _set_secret(world, a, row, SECRET)).status_code == 200

    async def unreadable(*args: Any, **kwargs: Any) -> None:  # noqa: ANN401 - the service's own
        del args, kwargs

    monkeypatch.setattr(runs, "credential_for_run", unreadable)
    done = await _process(world, a, await _dry_run(world, a, row))
    assert (done["status"], done["failure"]) == ("failed", file_drop.CREDENTIAL_UNREADABLE)
    assert served["asked"] == []


async def test_a_source_paused_mid_run_stops_between_batches(
    world: World, served: dict[str, Any], scanner: FakeScanner
) -> None:
    """Lane B's I2 condition: "removed or paused" stops a running run at its next batch."""
    del scanner
    a = world.a
    served["body"] = _csv(core.BATCH * 2 + 50)
    row = await _drop(world, a)
    run_id = await _dry_run(world, a, row)
    first_batch_last_row = core.BATCH + 1

    async def pausing(session: Any, run: ImportRun) -> core.RowReader:  # noqa: ANN401 - the core's session
        reader = await runs.read_source(session, run)

        class _Pausing:
            replayable = reader.replayable

            def header(self) -> Any:  # noqa: ANN401 - the reader's own
                return reader.header()

            async def rows(self) -> AsyncIterator[core.SourceRow]:
                async for found in reader.rows():
                    if found.number == first_batch_last_row + 2:  # the first batch committed
                        paused = await _put(world, a, row, enabled=False)
                        assert paused.status_code == 200, paused.text
                    yield found

        return _Pausing()

    done = await _process(world, a, run_id, pausing)
    assert done["status"] == "cancelled"
    assert done["processed"] == core.BATCH
    assert done["resume_after"] == first_batch_last_row
    # Switched on again: it runs as before; an edit that keeps it on asks nothing.
    fresh = (await world.call("GET", f"{BASE}/{row['id']}", a, a.admin)).json()
    on = await _put(world, a, fresh, enabled=True)
    assert on.status_code == 200, on.text
    again = await _dry_run(world, a, on.json())
    renamed = await _put(world, a, on.json(), name=f"Drop {uuid.uuid4().hex[:6]}")
    assert renamed.status_code == 200, renamed.text
    asked = await world.sql(
        "SELECT cancel_requested FROM import_runs WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(again),
    )
    assert asked[0]["cancel_requested"] is False


async def test_a_drop_applied_for_real_makes_its_records_and_counts_its_failures(
    world: World, served: dict[str, Any], scanner: FakeScanner
) -> None:
    """Lane B's I3 review, 6: the apply path, not only the dry run (I2 tested only that, and
    missed that no source could make an asset). Made and failed counted, as the identity."""
    del scanner
    a = world.a
    prefix = uuid.uuid4().hex[:6]
    await _product(world, a, "laptop", prefix)
    served["body"] = (
        "serial_number,name,product\n"
        f"FD-{prefix}-1,Laptop 1,{prefix}\n"
        f"FD-{prefix}-2,Laptop 2,{prefix}\n"
        f"FD-{prefix}-3,Laptop 3,no such product {prefix}\n"
    ).encode()
    row = await _source(
        world, a, connector="file_drop", settings=DROP,
        mapping=["serial_number", "name", "product"],
    )  # fmt: skip
    await _asset_rights(world, a, row)
    started = await world.call("POST", f"{BASE}/{row['id']}/runs?dry_run=false", a, a.admin)
    assert started.status_code == 202, started.text
    await _process(world, a, str(started.json()["id"]))
    run = await world.sql(
        "SELECT status, created_count, updated_count, failed_count FROM import_runs"
        " WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(started.json()["id"]),
    )
    assert dict(run[0]) == {
        "status": "done",
        "created_count": 2,
        "updated_count": 0,
        "failed_count": 1,
    }
    made = await world.sql(
        "SELECT serial_number, created_by FROM assets WHERE tenant_id = $1"
        " AND serial_number LIKE $2 ORDER BY serial_number",
        a.tenant,
        f"FD-{prefix}-%",
    )
    assert [(m["serial_number"], str(m["created_by"])) for m in made] == [
        (f"FD-{prefix}-1", row["service_identity_id"]),
        (f"FD-{prefix}-2", row["service_identity_id"]),
    ]
