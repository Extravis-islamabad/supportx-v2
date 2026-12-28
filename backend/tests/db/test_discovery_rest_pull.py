"""A REST pull source (WP-065 I3; ADR-059 on ADR-061). Real PostgreSQL, no real network.

The guarded client runs for real against httpcore's mock backend (`runs.use_rest_egress`), each
connection answered with the next queued page of our own data in Graph's documented device-list
shape (D-243: not a recording). Two new organisations per test (rule 5h). Lane B's I3 review:
- settings: the closed OData query list over the API; a REST source needs a match key; a
  credential with a line break is refused when saved (Q1, conditions 7 and 8);
- a new client ID or token address origin forgets the credential (condition 7);
- a dry run reads every page as the source; tenant B is never asked;
- a run killed after its first batch reads again from page 1 and makes nothing twice (8);
- a run cancelled while waiting for a Retry-After stops during the wait (4).
"""

import json
import uuid
from collections.abc import AsyncIterator, Iterator
from typing import Any

import httpcore
import pytest

from app.core.tenancy import TenantContext
from app.modules.assets.service import import_target
from app.modules.discovery.domain import rest_pull as rest_rules
from app.modules.discovery.service import runs
from app.shared.imports import domain as core
from app.shared.imports import runs as core_runs
from app.shared.imports.models import ImportRun
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_assets_api import _product
from tests.db.test_discovery_file_drop import _put
from tests.db.test_discovery_sources_api import (
    BASE,
    REST,
    SECRET,
    _add,
    _asset_rights,
    _source,
    key_ring,
)
from tests.db.test_incidents_api import Org, World, field_codes

__all__ = ["key_ring", "module_world", "shared_world"]  # the fixtures, re-used

pytestmark = [pytest.mark.db, MODULE_LOOP]

HOST = "https://graph.example.test"
URL = f"{HOST}/v1.0/deviceManagement/managedDevices"
MAPPING = ["serial_number", "name", "product"]  # serialNumber, deviceName, model


def _devices(prefix: str, numbers: range) -> list[dict[str, object]]:
    return [
        {"serialNumber": f"RP-{prefix}-{i:04d}", "deviceName": f"Device {i}", "model": prefix}
        for i in numbers
    ]


def _page(records: list[dict[str, object]], next_link: str | None = None) -> list[bytes]:
    body: dict[str, object] = {"value": records}
    if next_link is not None:
        body["@odata.nextLink"] = next_link
    raw = json.dumps(body).encode()
    head = f"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {len(raw)}"
    return [f"{head}\r\n\r\n".encode(), raw]


async def _public(host: str, port: int) -> list[Any]:
    del host, port
    import ipaddress  # noqa: PLC0415 - this helper only

    return [ipaddress.ip_address("93.184.216.34")]


class _Pages(httpcore.AsyncMockBackend):
    """Each connection answers with the next queued response; the request lines are kept."""

    def __init__(self) -> None:
        super().__init__([])
        self.queue: list[list[bytes]] = []
        self.asked: list[bytes] = []

    async def connect_tcp(self, *args: object, **kwargs: object) -> httpcore.AsyncNetworkStream:
        del args, kwargs
        assert self.queue, "the pull asked for more than was queued"
        index = len(self.asked)
        self.asked.append(b"")
        pages = self

        class _Stream(httpcore.AsyncMockStream):
            async def write(self, buffer: bytes, timeout: float | None = None) -> None:  # noqa: ASYNC109 - httpcore's own signature
                del timeout
                pages.asked[index] += buffer

        return _Stream(self.queue.pop(0))


@pytest.fixture(autouse=True)
def worker_settings(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """The reader reads the worker's settings: here, the app's (with the test key ring)."""
    monkeypatch.setattr(runs, "get_settings", lambda: world.app.state.settings)


@pytest.fixture
def api() -> Iterator[_Pages]:
    pages = _Pages()
    runs.use_rest_egress({"resolver": _public, "backend": pages})
    yield pages
    runs.use_rest_egress(None)


async def _pull_source(world: World, org: Org, **overrides: Any) -> dict[str, Any]:  # noqa: ANN401 - JSON
    body = {"settings": {"url": URL, "auth": "api_key"}, "mapping": MAPPING} | overrides
    return await _source(world, org, **body)


async def _key(world: World, org: Org, row: dict[str, Any], value: str = SECRET) -> Any:  # noqa: ANN401 - the response
    return await world.call(
        "PUT", f"{BASE}/{row['id']}/credential", org, org.admin,
        json={"secret_type": "api_token", "value": value},
        headers={"If-Match": f'"{row["version"]}"'},
    )  # fmt: skip


async def _start(world: World, org: Org, row: dict[str, Any], *, dry_run: bool) -> str:
    flag = "true" if dry_run else "false"
    started = await world.call("POST", f"{BASE}/{row['id']}/runs?dry_run={flag}", org, org.admin)
    assert started.status_code == 202, started.text
    return str(started.json()["id"])


async def _process(
    world: World, org: Org, run_id: str, reader: core_runs.ReaderFor = runs.read_source
) -> dict[str, Any]:
    await core_runs.process(world.app.state.db, org.tenant, uuid.UUID(run_id), reader)
    found = await world.sql(
        "SELECT status, failure, processed, created_count, updated_count, failed_count,"
        " cancel_requested"
        " FROM import_runs WHERE tenant_id = $1 AND id = $2",
        org.tenant,
        uuid.UUID(run_id),
    )
    return dict(found[0])


async def _assets(world: World, org: Org, prefix: str) -> list[str]:
    found = await world.sql(
        "SELECT serial_number FROM assets WHERE tenant_id = $1 AND serial_number LIKE $2"
        " AND deleted_at IS NULL ORDER BY serial_number",
        org.tenant,
        f"RP-{prefix}-%",
    )
    return [str(r["serial_number"]) for r in found]


# --- settings (Q1, conditions 7 and 8) ------------------------------------------------------


async def test_the_query_is_a_closed_list_and_nothing_else_is_stored(world: World) -> None:
    a = world.a
    for query, code in (
        ("$top=100&$select=id,serialNumber", None),
        ("sig=abc", rest_rules.QUERY_NOT_ALLOWED),
        ("apikey=abc", rest_rules.QUERY_NOT_ALLOWED),
        ("$expand=detectedApps", rest_rules.QUERY_NOT_ALLOWED),
    ):
        made = await _add(world, a, settings={"url": f"{URL}?{query}", "auth": "api_key"})
        if code is None:
            assert made.status_code == 201, made.text
        else:
            assert made.status_code == 422, made.text
            assert field_codes(made) == {"settings.url": code}
    oauth = await _add(world, a, settings={"url": URL, "auth": "oauth_client_credentials"})
    assert field_codes(oauth) == {
        "settings.token_url": rest_rules.SETTING_REQUIRED,
        "settings.client_id": rest_rules.SETTING_REQUIRED,
    }


async def test_a_rest_source_needs_a_match_key(world: World) -> None:
    """A restart reads again from row 1; only the match key keeps it from making twice (#8)."""
    made = await _add(world, world.a, settings=REST, match_key=None)
    assert made.status_code == 422, made.text
    assert field_codes(made) == {"match_key": rest_rules.MATCH_KEY_REQUIRED}


async def test_a_credential_with_a_line_break_is_refused_and_ends_are_trimmed(
    world: World,
) -> None:
    """Lane B's I3 condition 7: refused when saved, with a label (egress refuses it too)."""
    a = world.a
    row = await _pull_source(world, a)
    refused = await _key(world, a, row, "fake-token\r\nX-Injected: 1")
    assert refused.status_code == 422, refused.text
    assert field_codes(refused) == {"value": rest_rules.CREDENTIAL_INVALID}
    assert (await _key(world, a, row, f"{SECRET}\n")).status_code == 200  # a pasted line end


async def test_a_new_client_or_token_origin_forgets_the_credential(world: World) -> None:
    a = world.a
    oauth = {
        "url": URL,
        "auth": "oauth_client_credentials",
        "token_url": "https://login.example.test/t/oauth2/v2.0/token",
        "client_id": "client-for-tests",
    }
    row = await _pull_source(world, a, settings=oauth)
    keyed = await world.call(
        "PUT", f"{BASE}/{row['id']}/credential", a, a.admin,
        json={"secret_type": "client_secret", "value": SECRET},
        headers={"If-Match": f'"{row["version"]}"'},
    )  # fmt: skip
    assert keyed.status_code == 200, keyed.text
    row = keyed.json()
    kept = await _put(world, a, row, settings=oauth | {"scope": f"{HOST}/.default"})
    assert kept.status_code == 200, kept.text
    assert kept.json()["has_credential"] is True
    moved = await _put(world, a, kept.json(), settings=oauth | {"client_id": "another-client"})
    assert moved.status_code == 200, moved.text
    assert moved.json()["has_credential"] is False


# --- reading --------------------------------------------------------------------------------


async def test_a_dry_run_reads_every_page_as_the_source(world: World, api: _Pages) -> None:
    a = world.a
    prefix = uuid.uuid4().hex[:6]
    await _product(world, a, "laptop", prefix)
    row = await _pull_source(world, a)
    assert (await _key(world, a, row)).status_code == 200
    api.queue += [
        _page(_devices(prefix, range(3)), f"{URL}?$skiptoken=fake-skiptoken-for-tests"),
        _page(_devices(prefix, range(3, 5))),
    ]
    done = await _process(world, a, await _start(world, a, row, dry_run=True))
    assert (done["status"], done["failure"], done["processed"]) == ("checked", None, 5)
    assert await _assets(world, a, prefix) == []  # a dry run changes nothing
    first, second = api.asked
    assert first.startswith(b"GET /v1.0/deviceManagement/managedDevices ")
    assert f"authorization: bearer {SECRET}".encode() in first.lower()
    assert b"$skiptoken=fake-skiptoken-for-tests" in second.split(b"\r\n")[0]


async def test_a_run_with_a_stored_bad_setting_or_no_match_key_fails_before_any_call(
    world: World, api: _Pages
) -> None:
    """Rules tightened after a save are re-checked at run start (fail closed)."""
    a = world.a
    row = await _pull_source(world, a)
    assert (await _key(world, a, row)).status_code == 200
    run_id = await _start(world, a, row, dry_run=True)
    await world.sql(
        "UPDATE import_sources SET match_key = NULL WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(row["id"]),
    )
    done = await _process(world, a, run_id)
    assert (done["status"], done["failure"]) == ("failed", rest_rules.MATCH_KEY_REQUIRED)
    assert api.asked == []


async def test_tenant_b_is_never_asked(world: World, api: _Pages) -> None:
    a, b = world.a, world.b
    row = await _pull_source(world, b)
    run_id = await _start(world, b, row, dry_run=True)
    await core_runs.process(world.app.state.db, a.tenant, uuid.UUID(run_id), runs.read_source)
    found = await world.sql(
        "SELECT status FROM import_runs WHERE tenant_id = $1 AND id = $2",
        b.tenant,
        uuid.UUID(run_id),
    )
    assert found[0]["status"] == "queued"  # tenant A's worker never sees B's run
    assert api.asked == []


@pytest.fixture
def whole_batches(monkeypatch: pytest.MonkeyPatch) -> None:
    """The core's first batch applied whole, however busy the machine is.

    These tests act at a batch boundary (a kill, a role taken away after row BATCH + 1) and count
    what the first batch made. The asset target also stops a batch after BATCH_SECONDS and
    leaves the rest to the core's next batch, so under load part of the first 100 rows slipped
    past the boundary and the counts depended on the machine's speed (72 or 15 instead of 100,
    on main too at load ~22). The time bound isn't what these tests are about: lifted here.
    """
    monkeypatch.setattr(import_target, "BATCH_SECONDS", 600.0)


@pytest.mark.usefixtures("whole_batches")
async def test_a_run_killed_after_page_one_reads_again_and_makes_nothing_twice(
    world: World, api: _Pages
) -> None:
    """Lane B's I3 condition 8, with lane C's core: a restart reads from page 1 again, and the
    match key updates what the first attempt made instead of making it twice."""
    a = world.a
    prefix = uuid.uuid4().hex[:6]
    await _product(world, a, "laptop", prefix)
    row = await _pull_source(world, a)
    assert (await _key(world, a, row)).status_code == 200
    await _asset_rights(world, a, row)
    total = core.BATCH + 20
    pages = [
        _page(_devices(prefix, range(core.BATCH + 10)), f"{URL}?$skiptoken=p2"),
        _page(_devices(prefix, range(core.BATCH + 10, total))),
    ]
    api.queue += [list(p) for p in pages]
    run_id = await _start(world, a, row, dry_run=False)

    async def dying(session: Any, run: ImportRun) -> core.RowReader:  # noqa: ANN401 - the core's session
        reader = await runs.read_source(session, run)

        class _Dying:
            replayable = reader.replayable

            def header(self) -> Any:  # noqa: ANN401 - the reader's own
                return reader.header()

            async def rows(self) -> AsyncIterator[core.SourceRow]:
                async for found in reader.rows():
                    if found.number == core.BATCH + 2:  # the first batch is committed
                        msg = "worker died"
                        raise RuntimeError(msg)
                    yield found

        return _Dying()

    with pytest.raises(RuntimeError, match="worker died"):
        await _process(world, a, run_id, dying)

    assert len(await _assets(world, a, prefix)) == core.BATCH
    assert len(api.queue) == 1  # it died before asking for page 2
    api.queue[:] = [list(p) for p in pages]  # the live system answers again from page 1
    done = await _process(world, a, run_id)
    assert (done["status"], done["failure"]) == ("done", None)
    made = await _assets(world, a, prefix)
    assert len(made) == len(set(made)) == total  # every device once, none twice


async def test_a_source_applies_as_its_identity_and_only_with_its_rights(
    world: World, api: _Pages
) -> None:
    """A run acts as the source's identity (ADR-059): without the asset rights its roles give,
    every row is refused; with them, the records are made, by that identity."""
    a = world.a
    prefix = uuid.uuid4().hex[:6]
    await _product(world, a, "laptop", prefix)
    row = await _pull_source(world, a)
    assert (await _key(world, a, row)).status_code == 200
    api.queue.append(_page(_devices(prefix, range(2))))
    refused = await _process(world, a, await _start(world, a, row, dry_run=False))
    assert (refused["status"], refused["created_count"]) == ("done", 0)
    kept = await world.sql(
        "SELECT problems::text AS p FROM import_rows WHERE tenant_id = $1 AND run_id IN"
        " (SELECT id FROM import_runs WHERE tenant_id = $1 AND source_id = $2)",
        a.tenant,
        uuid.UUID(row["id"]),
    )
    assert kept
    assert all('"permission_denied"' in str(k["p"]) for k in kept), kept
    assert await _assets(world, a, prefix) == []
    await _asset_rights(world, a, row)
    api.queue.append(_page(_devices(prefix, range(2))))
    done = await _process(world, a, await _start(world, a, row, dry_run=False))
    assert (done["status"], done["created_count"]) == ("done", 2)
    assert len(await _assets(world, a, prefix)) == 2
    made_by = await world.sql(
        "SELECT DISTINCT created_by FROM assets WHERE tenant_id = $1 AND serial_number LIKE $2",
        a.tenant,
        f"RP-{prefix}-%",
    )
    assert [str(m["created_by"]) for m in made_by] == [row["service_identity_id"]]
    # History names the source's identity (shown as "Import: <source>"), never the admin.
    history = await world.sql(
        "SELECT DISTINCT f.actor_id, f.source FROM field_changes f JOIN assets a"
        " ON a.tenant_id = f.tenant_id AND a.id = f.record_id"
        " WHERE a.tenant_id = $1 AND a.serial_number LIKE $2",
        a.tenant,
        f"RP-{prefix}-%",
    )
    assert [(h["actor_id"], h["source"]) for h in history] == [
        (row["service_identity_id"], "import")
    ]
    shown = await world.sql(
        "SELECT display_name FROM users WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        uuid.UUID(row["service_identity_id"]),
    )
    assert row["name"] in shown[0]["display_name"]


async def test_money_fields_need_the_identitys_own_money_right(world: World, api: _Pages) -> None:
    """Lane B's I3 review, 3: D-157 holds for a source exactly as for a person."""
    a = world.a
    prefix = uuid.uuid4().hex[:6]
    await _product(world, a, "laptop", prefix)
    row = await _pull_source(world, a, mapping=[*MAPPING, "purchase_price"])
    assert (await _key(world, a, row)).status_code == 200
    await _asset_rights(world, a, row)  # assets.manage, but not view_financials
    priced = [d | {"price": "1200.00"} for d in _devices(prefix, range(2))]
    api.queue.append(_page(priced))
    done = await _process(world, a, await _start(world, a, row, dry_run=False))
    assert (done["status"], done["created_count"]) == ("done", 0)
    assert await _assets(world, a, prefix) == []


@pytest.mark.usefixtures("whole_batches")
async def test_a_role_taken_away_mid_run_stops_the_next_batch(world: World, api: _Pages) -> None:
    """Lane B's I3 review, 4: the identity's subject is compiled again for every batch."""
    a = world.a
    prefix = uuid.uuid4().hex[:6]
    await _product(world, a, "laptop", prefix)
    row = await _pull_source(world, a)
    assert (await _key(world, a, row)).status_code == 200
    role = await _asset_rights(world, a, row)
    total = core.BATCH + 20
    api.queue.append(_page(_devices(prefix, range(total))))
    run_id = await _start(world, a, row, dry_run=False)

    async def revoking(session: Any, run: ImportRun) -> core.RowReader:  # noqa: ANN401 - the core's session
        reader = await runs.read_source(session, run)

        class _Revoking:
            replayable = reader.replayable

            def header(self) -> Any:  # noqa: ANN401 - the reader's own
                return reader.header()

            async def rows(self) -> AsyncIterator[core.SourceRow]:
                async for found in reader.rows():
                    if found.number == core.BATCH + 2:  # the first batch is committed
                        taken = await world.call(
                            "DELETE", f"{BASE}/{row['id']}/run-as/roles/{role}", a, a.admin
                        )
                        assert taken.status_code in {200, 204}, taken.text
                    yield found

        return _Revoking()

    done = await _process(world, a, run_id, revoking)
    assert done["status"] == "done"
    assert (done["created_count"], done["failed_count"]) == (core.BATCH, total - core.BATCH)
    assert len(await _assets(world, a, prefix)) == core.BATCH


async def test_a_run_cancelled_during_a_retry_after_wait_stops_in_the_wait(
    world: World, api: _Pages
) -> None:
    """Lane B's I3 condition 4: a person's stop is seen during the wait, not after it."""
    a = world.a
    prefix = uuid.uuid4().hex[:6]
    await _product(world, a, "laptop", prefix)
    row = await _pull_source(world, a)
    assert (await _key(world, a, row)).status_code == 200
    busy = b'{"error":{"code":"TooManyRequests"}}'
    api.queue += [
        _page(_devices(prefix, range(2)), f"{URL}?$skiptoken=p2"),
        [
            f"HTTP/1.1 429 X\r\nRetry-After: 30\r\nContent-Length: {len(busy)}\r\n\r\n".encode(),
            busy,
        ],
    ]
    run_id = await _start(world, a, row, dry_run=True)
    slept: list[float] = []

    async def sleep(seconds: float) -> None:
        slept.append(seconds)
        if len(slept) == 1:  # a person stops the run during the wait
            async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
                run = await session.get(ImportRun, uuid.UUID(run_id))
                assert run is not None
                run.cancel_requested = True

    runs.use_rest_egress({"resolver": _public, "backend": api}, sleep=sleep)
    done = await _process(world, a, run_id)
    assert done["status"] == "cancelled"  # page 1's two rows never reached a batch
    assert sum(slept) < 30
