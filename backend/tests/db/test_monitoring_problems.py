"""MonetX problems into incidents (WP-053 S7a): the webhook, the handler, catch-up, policies.

Work items' entry point (#647) isn't on main yet, so a contract-shaped stand-in (`FakeEntry`) is
registered for these tests; with none registered every path refuses (tested first).
"""

import json
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select, text

from app.core.errors import NotFound
from app.core.tenancy import TenantContext
from app.modules.identity_access import Subject
from app.modules.monitoring_integrations.infra.models import MonitoringProblem
from app.modules.monitoring_integrations.service import connections, health, problems, topology
from app.modules.monitoring_integrations.service.incident_port import (
    IncidentRef,
    IncidentRefused,
    NewIncident,
    clear_incident_entry,
    register_incident_entry,
)
from app.shared.api.ratelimit import RATE_LIMITER_STATE, Decision
from app.shared.crypto import signing
from app.shared.files.keyring import KeyRing
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import Org, World
from tests.db.test_users_api import seed_users
from tests.monetx_fake import FakeMonetX
from tests.read_only import make_read_only

__all__ = ["module_world", "shared_world"]  # the fixtures, re-used
pytestmark = [pytest.mark.db, MODULE_LOOP]

BASE = "/monitoring/connections"
TOKEN = f"fake-monetx-{uuid.uuid4().hex}"  # a stand-in's value, made per run


@dataclass
class FakeEntry:
    """Work items' entry point as #647 agreed it: one record per key, versions, recovery."""

    records: dict[str, uuid.UUID] = field(default_factory=dict)
    versions: dict[str, int] = field(default_factory=dict)
    closed: set[str] = field(default_factory=set)
    touched: set[str] = field(default_factory=set)
    refuse: str | None = None
    refuse_as_app_error: str | None = None  # an AppError narrowed at its raise site
    calls: list[tuple[str, str, int]] = field(default_factory=list)
    actors: list[uuid.UUID] = field(default_factory=list)
    made: dict[str, NewIncident] = field(default_factory=dict)

    async def create(self, session: Any, actor: Subject, incident: NewIncident) -> IncidentRef:  # noqa: ANN401 - unused
        del session
        self.actors.append(actor.user_id)
        self.calls.append(("create", incident.external_id, incident.version))
        if self.refuse:
            raise IncidentRefused(self.refuse)
        if self.refuse_as_app_error:
            raise NotFound(code=self.refuse_as_app_error)
        key = incident.external_id
        self.made[key] = incident
        if key in self.records:
            return IncidentRef(self.records[key], "INC-1", created=False, decision="exists")
        self.records[key] = uuid.uuid4()
        self.versions[key] = incident.version
        return IncidentRef(self.records[key], "INC-1", created=True, decision="created")

    async def update(self, session: Any, actor: Subject, **kw: Any) -> IncidentRef | None:  # noqa: ANN401 - unused, keyword contract
        del session, actor
        key = kw["external_id"]
        self.calls.append(("update", key, kw["version"]))
        if key not in self.records:
            return None
        if key in self.closed:
            return IncidentRef(self.records[key], "INC-1", created=False, decision="closed_noop")
        self.versions[key] = kw["version"]
        return IncidentRef(self.records[key], "INC-1", created=False, decision="updated")

    async def recovered(self, session: Any, actor: Subject, **kw: Any) -> IncidentRef | None:  # noqa: ANN401 - unused, keyword contract
        del session, actor
        key = kw["external_id"]
        self.calls.append(("recovered", key, kw["version"]))
        if key not in self.records:
            return None
        if key in self.closed:
            return IncidentRef(self.records[key], "INC-1", created=False, decision="closed_noop")
        resolve = kw["resolve"] and key not in self.touched
        if resolve:
            self.closed.add(key)
        decision = "resolved" if resolve else "noted"
        return IncidentRef(self.records[key], "INC-1", created=False, decision=decision)


@pytest.fixture
async def monetx(world: World) -> AsyncIterator[FakeMonetX]:
    fake = FakeMonetX()
    settings = world.app.state.settings
    world.app.state.settings = settings.model_copy(
        update={"files_keys": SecretStr(KeyRing.generate())}
    )
    connections.set_transport_factory(lambda _row, _token, _settings: fake)
    health.use_cache(None)
    problems.use_replay(None)
    yield fake
    connections.set_transport_factory(None)
    problems.use_replay(None)
    world.app.state.settings = settings


@pytest.fixture
def entry() -> Iterator[FakeEntry]:
    fake = FakeEntry()
    register_incident_entry(fake)
    yield fake
    clear_incident_entry()


async def _connection(world: World, org: Org) -> dict[str, Any]:
    made = await world.call(
        "POST",
        BASE,
        org,
        org.admin,
        json={"name": f"MonetX {uuid.uuid4().hex[:6]}", "base_url": "https://m.example.com",
              "token": TOKEN},
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )  # fmt: skip
    assert made.status_code == 201, made.text
    out = dict(made.json())
    # The address MonetX posts to names the tenant and the connection (#660): not a secret.
    assert out["webhook_url"].endswith(f"/api/v1/monitoring/webhooks/{org.tenant}/{out['id']}")
    return out


async def _secret(world: World, org: Org, connection: dict[str, Any]) -> str:
    fresh = await world.call("GET", f"{BASE}/{connection['id']}", org, org.admin)
    made = await world.call(
        "POST",
        f"{BASE}/{connection['id']}/webhook-secret",
        org,
        org.admin,
        headers={"If-Match": fresh.headers["ETag"]},
    )
    assert made.status_code == 200, made.text
    assert made.headers["Cache-Control"] == "no-store"
    return str(made.json()["secret"])


async def _policy_by_sql(
    world: World, org: Org, connection_id: str, rules: dict[str, Any], *, account: uuid.UUID
) -> None:
    """An enabled policy, written directly (the enable-time rights check is tested on its own)."""
    await world.sql(
        "INSERT INTO monitoring_policies (id, tenant_id, connection_id, name, rules, enabled,"
        " service_account_id) VALUES ($1, $2, $3, 'P', $4::jsonb, true, $5)",
        uuid.uuid4(),
        org.tenant,
        uuid.UUID(connection_id),
        json.dumps({"template_id": str(uuid.uuid4()), **rules}),
        account,
    )


def _problem(**over: Any) -> dict[str, Any]:  # noqa: ANN401 - JSON
    return {
        "id": "P-1",
        "version": 1,
        "state": "open",
        "severity": "major",
        "title": "Switch down",
        "device_ids": ["d9"],
        "opened_at": "2026-12-01T10:00:00+00:00",
    } | over


def _path(connection: dict[str, Any]) -> str:
    """The webhook's path, from the address the connection view shows (S7a, #660)."""
    return str(urlsplit(str(connection["webhook_url"])).path)


async def _deliver(
    world: World,
    connection: dict[str, Any],
    secret: str,
    items: list[dict[str, Any]],
    *,
    delivery: str | None = None,
    when: int | None = None,
) -> httpx.Response:
    body = json.dumps({"problems": items}).encode()
    headers = signing.sign([secret.encode()], when or int(time.time()), body)
    headers["X-MonetX-Delivery"] = delivery or uuid.uuid4().hex
    headers["Content-Type"] = "application/json"
    return await world.client.post(_path(connection), content=body, headers=headers)


async def _rows(world: World, org: Org) -> dict[str, MonitoringProblem]:
    async with world.app.state.db.tenant_session(TenantContext(org.tenant)) as session:
        return {r.external_id: r for r in await session.scalars(select(MonitoringProblem))}


# --- without the entry point, nothing happens -----------------------------------------------------


async def test_without_the_entry_point_a_verified_delivery_refuses_and_stores_nothing(
    world: World, monetx: FakeMonetX
) -> None:
    del monetx
    clear_incident_entry()
    connection = await _connection(world, world.a)
    secret = await _secret(world, world.a, connection)
    answered = await _deliver(world, connection, secret, [_problem()])
    assert answered.status_code == 503, answered.text
    assert answered.json()["code"] == "monitoring_incidents_not_available"
    assert await _rows(world, world.a) == {}


# --- the webhook --------------------------------------------------------------------------------


async def test_a_good_delivery_creates_once_and_a_repeat_or_older_version_does_nothing(
    world: World, monetx: FakeMonetX, entry: FakeEntry
) -> None:
    del monetx
    connection = await _connection(world, world.a)
    secret = await _secret(world, world.a, connection)
    await _policy_by_sql(world, world.a, connection["id"], {}, account=world.a.admin)
    first = await _deliver(world, connection, secret, [_problem(version=2)], delivery="d-1")
    assert (first.status_code, first.json()["received"]) == (200, 1)
    again = await _deliver(world, connection, secret, [_problem(version=2)], delivery="d-1")
    assert (again.status_code, again.json()["received"]) == (200, 0)  # a repeat delivery
    older = await _deliver(world, connection, secret, [_problem(version=1)])
    assert older.status_code == 200
    assert [c[0] for c in entry.calls] == ["create"]  # one incident, ever
    assert entry.actors == [world.a.admin]  # as the policy's account
    row = (await _rows(world, world.a))["P-1"]
    assert (row.version, row.decision, row.work_item_id) == (2, "created", entry.records["P-1"])
    stored = await world.sql(
        "SELECT to_jsonb(p) AS r FROM monitoring_problems p WHERE tenant_id = $1", world.a.tenant
    )
    assert "Switch down" not in json.dumps([dict(r) for r in stored], default=str)  # no title copy


UNVERIFIED = [
    "malformed_tenant",
    "malformed_connection",
    "unknown_tenant",
    "connection_under_another_tenant",
    "bad_signature",
    "another_connections_secret",
    "stale",
    "future",
    "altered_body",
    "no_signature",
    "no_timestamp",
    "empty_body",
    "unknown_connection",
    "no_secret_set",
]


# Well outside the window (|now - timestamp| <= 300 is accepted). Not 301: `now` is floored here
# and floored again by the server after the setup and the request, so crossing one second boundary
# made the server's now t+1 and a "301 s ahead" delivery exactly 300 s ahead, accepted (#712 and
# #713's queue groups, 2026-12-03). The 301/299 edges are pinned in test_problems_domain.py with a
# fixed now.
OUTSIDE = signing.TOLERANCE_SECONDS + 120


@pytest.mark.parametrize("case", UNVERIFIED)
async def test_every_unverified_delivery_gets_the_same_401(  # noqa: C901, PLR0912 - one branch per case, flat
    world: World, monetx: FakeMonetX, entry: FakeEntry, case: str
) -> None:
    """lane C's and the coordinator's #660 cases: each is the same fixed 401, nothing handled."""
    del monetx
    connection = await _connection(world, world.a)
    secret = await _secret(world, world.a, connection)
    other = await _connection(world, world.a)
    other_secret = await _secret(world, world.a, other)
    bare = await _connection(world, world.a)  # no webhook secret was ever made for it
    await _policy_by_sql(world, world.a, connection["id"], {}, account=world.a.admin)
    tenant, target, used = str(world.a.tenant), connection["id"], secret
    body = json.dumps({"problems": [_problem()]}).encode()
    now = int(time.time())
    headers = signing.sign([used.encode()], now, body)
    if case == "bad_signature":
        headers = signing.sign([b"not-the-secret"], now, body)
    elif case == "another_connections_secret":
        headers = signing.sign([other_secret.encode()], now, body)
    elif case == "stale":
        headers = signing.sign([used.encode()], now - OUTSIDE, body)
    elif case == "future":
        headers = signing.sign([used.encode()], now + OUTSIDE, body)
    elif case == "altered_body":
        body = json.dumps({"problems": [_problem(severity="critical")]}).encode()
    elif case == "no_signature":
        del headers[signing.SIGNATURE_HEADER]
    elif case == "no_timestamp":
        del headers[signing.TIMESTAMP_HEADER]
    elif case == "empty_body":
        body = b""
    elif case == "unknown_connection":
        target = str(uuid.uuid4())
    elif case == "malformed_tenant":
        tenant = "not-a-uuid"
    elif case == "malformed_connection":
        target = "not-a-uuid"
    elif case == "unknown_tenant":
        tenant = str(uuid.uuid4())
    elif case == "connection_under_another_tenant":
        tenant = str(world.b.tenant)  # A's connection ID under tenant B's ID
    else:  # no_secret_set
        target = bare["id"]
    headers["X-MonetX-Delivery"] = uuid.uuid4().hex
    answered = await world.client.post(
        f"/api/v1/monitoring/webhooks/{tenant}/{target}", content=body, headers=headers
    )
    assert answered.status_code == 401, answered.text
    assert answered.json()["code"] == "monitoring_webhook_refused"
    assert answered.json()["params"] == {}  # the same answer: nothing says why
    assert entry.calls == []
    assert await _rows(world, world.a) == {}


async def test_a_read_only_tenants_signed_delivery_still_creates_the_incident(
    world: World, monetx: FakeMonetX, entry: FakeEntry, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D-201: MonetX alerts are intake, so a suspended (read-only) tenant still gets incidents."""
    del monetx
    connection = await _connection(world, world.a)
    secret = await _secret(world, world.a, connection)
    await _policy_by_sql(world, world.a, connection["id"], {}, account=world.a.admin)
    make_read_only(monkeypatch, world.app.state.entitlements, world.a.tenant)
    answered = await _deliver(world, connection, secret, [_problem()])
    assert (answered.status_code, answered.json()["received"]) == (200, 1), answered.text
    assert [c[0] for c in entry.calls] == ["create"]
    assert (await _rows(world, world.a))["P-1"].decision == "created"


async def test_a_read_only_tenants_catch_up_still_creates_the_incident(
    world: World, monetx: FakeMonetX, entry: FakeEntry, monkeypatch: pytest.MonkeyPatch
) -> None:
    connection = await _connection(world, world.a)
    await _policy_by_sql(world, world.a, connection["id"], {}, account=world.a.admin)
    make_read_only(monkeypatch, world.app.state.entitlements, world.a.tenant)
    monetx.problems = [_problem(id="while-read-only")]
    counts = await problems.catch_up(
        world.app.state.db, world.app.state.settings, world.a.tenant, uuid.UUID(connection["id"])
    )
    assert counts == {"created": 1}
    assert [c[1] for c in entry.calls] == ["while-read-only"]


async def test_a_delivery_for_tenant_as_connection_never_writes_for_tenant_b(
    world: World, monetx: FakeMonetX, entry: FakeEntry
) -> None:
    """The coordinator's #660 rule: the tenant is the connection's, whatever the body names."""
    monetx.devices = [{"id": "b-dev", "name": "b-host", "kind": "server"}]
    theirs = await _connection(world, world.b)  # tenant B maps a device `b-dev` to its CI
    await world.call("POST", f"{BASE}/{theirs['id']}/runs", world.b, world.b.admin)
    async with world.app.state.db.tenant_session(TenantContext(world.b.tenant)) as session:
        await topology.run_tenant(session, world.app.state.settings)
    mine = await _connection(world, world.a)
    secret = await _secret(world, world.a, mine)
    await _policy_by_sql(world, world.a, mine["id"], {}, account=world.a.admin)
    answered = await _deliver(
        world,
        mine,
        secret,
        [_problem(id="cross", device_ids=["b-dev"], groups=[str(world.b.tenant)])],
    )
    assert answered.status_code == 200, answered.text
    b_rows = await world.sql(
        "SELECT count(*) AS n FROM monitoring_problems WHERE tenant_id = $1", world.b.tenant
    )
    assert b_rows[0]["n"] == 0  # nothing written for tenant B
    a_rows = await world.sql(
        "SELECT tenant_id, connection_id FROM monitoring_problems WHERE external_id = 'cross'"
    )
    assert [(r["tenant_id"], str(r["connection_id"])) for r in a_rows] == [
        (world.a.tenant, mine["id"])
    ]
    assert entry.calls == [("create", "cross", 1)]
    async with world.app.state.db.tenant_session(TenantContext(world.b.tenant)) as session:
        seen = (
            await session.execute(text("SELECT count(*) FROM monitoring_problems"))
        ).scalar_one()
    assert seen == 0  # and B's own session sees none of it


async def test_a_rotated_secret_overlaps_for_a_day(
    world: World, monetx: FakeMonetX, entry: FakeEntry
) -> None:
    del monetx
    connection = await _connection(world, world.a)
    old = await _secret(world, world.a, connection)
    new = await _secret(world, world.a, connection)
    await _policy_by_sql(world, world.a, connection["id"], {}, account=world.a.admin)
    assert (await _deliver(world, connection, old, [_problem(id="P-old")])).status_code == 200
    assert (await _deliver(world, connection, new, [_problem(id="P-new")])).status_code == 200
    assert {c[1] for c in entry.calls} == {"P-old", "P-new"}


async def test_another_tenants_connection_id_never_verifies(
    world: World, monetx: FakeMonetX, entry: FakeEntry
) -> None:
    del monetx
    mine = await _connection(world, world.a)
    theirs = await _connection(world, world.b)
    secret = await _secret(world, world.a, mine)
    answered = await _deliver(world, theirs, secret, [_problem()])
    assert answered.status_code == 401
    assert entry.calls == []


# --- the handler --------------------------------------------------------------------------------


async def test_every_problem_makes_an_incident_priced_and_routed_by_the_two_maps(
    world: World, monetx: FakeMonetX, entry: FakeEntry
) -> None:
    connection = await _connection(world, world.a)
    secret = await _secret(world, world.a, connection)
    # S6's import records each device's MonetX host group (0208's host_group).
    monetx.devices = [{"id": "d9", "name": "core-sw-9", "kind": "switch", "group": "dc-1"}]
    await world.call("POST", f"{BASE}/{connection['id']}/runs", world.a, world.a.admin)
    async with world.app.state.db.tenant_session(TenantContext(world.a.tenant)) as session:
        await topology.run_tenant(session, world.app.state.settings)
    network, edge, fallback = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    rules = {
        "priorities": {"warning": "p2"},
        "group_map": {"dc-1": str(network), "edge": str(edge)},
        "fallback_group_id": str(fallback),
    }
    await _policy_by_sql(world, world.a, connection["id"], rules, account=world.a.admin)
    await _deliver(
        world,
        connection,
        secret,
        [
            _problem(id="dev", severity="warning", device_ids=["d9"]),  # the device's host group
            _problem(id="own", severity="critical", device_ids=[], groups=["edge"]),
            _problem(id="none", severity="minor", device_ids=["unknown"]),
        ],
    )
    made = entry.made
    # D-194: no screening, every severity makes one; the map picks priority and group.
    assert (made["dev"].priority, made["dev"].group_id, len(made["dev"].ci_ids)) == (
        "p2",
        network,
        1,
    )
    assert (made["own"].priority, made["own"].group_id) == ("p1", edge)  # the default for critical
    assert (made["none"].priority, made["none"].group_id) == ("p3", fallback)
    rows = await _rows(world, world.a)
    assert {k: r.decision for k, r in rows.items()} == {
        "dev": "created",
        "own": "created",
        "none": "created",
    }


async def test_an_unmapped_device_still_makes_the_incident_without_cis(
    world: World, monetx: FakeMonetX, entry: FakeEntry
) -> None:
    del monetx, entry  # the stand-in must be registered
    connection = await _connection(world, world.a)
    secret = await _secret(world, world.a, connection)
    await _policy_by_sql(world, world.a, connection["id"], {}, account=world.a.admin)
    await _deliver(world, connection, secret, [_problem(device_ids=["not-mapped"])])
    row = (await _rows(world, world.a))["P-1"]
    assert (row.decision, row.device_ids) == ("created", ["not-mapped"])


async def test_recovery_resolves_untouched_by_default_and_never_a_worked_one(
    world: World, monetx: FakeMonetX, entry: FakeEntry
) -> None:
    del monetx
    connection = await _connection(world, world.a)
    secret = await _secret(world, world.a, connection)
    await _policy_by_sql(world, world.a, connection["id"], {}, account=world.a.admin)
    await _deliver(world, connection, secret, [_problem(id="R"), _problem(id="T")])
    entry.touched.add("T")  # a person worked on it (D-194, D-050: never auto-closed)
    await _deliver(world, connection, secret, [_problem(id="R", version=2, state="recovered")])
    await _deliver(world, connection, secret, [_problem(id="T", version=2, state="recovered")])
    rows = await _rows(world, world.a)
    assert (rows["R"].decision, rows["T"].decision) == ("resolved", "noted")

    other = await _connection(world, world.a)
    secret2 = await _secret(world, world.a, other)
    await _policy_by_sql(
        world, world.a, other["id"], {"resolve_on_recovery": False}, account=world.a.admin
    )
    await _deliver(world, other, secret2, [_problem(id="N")])
    await _deliver(world, other, secret2, [_problem(id="N", version=2, state="recovered")])
    assert (await _rows(world, world.a))["N"].decision == "noted"  # turned off: note only


async def test_a_hand_closed_incident_is_never_recreated(
    world: World, monetx: FakeMonetX, entry: FakeEntry
) -> None:
    del monetx
    connection = await _connection(world, world.a)
    secret = await _secret(world, world.a, connection)
    await _policy_by_sql(world, world.a, connection["id"], {}, account=world.a.admin)
    await _deliver(world, connection, secret, [_problem()])
    entry.closed.add("P-1")  # a person closed it
    await _deliver(world, connection, secret, [_problem(version=2, severity="critical")])
    assert [c[0] for c in entry.calls] == ["create", "update"]  # never a second create
    assert (await _rows(world, world.a))["P-1"].decision == "closed_noop"


async def test_a_refusal_is_kept_as_the_decision(
    world: World, monetx: FakeMonetX, entry: FakeEntry
) -> None:
    del monetx
    entry.refuse = "template_unusable"
    connection = await _connection(world, world.a)
    secret = await _secret(world, world.a, connection)
    await _policy_by_sql(world, world.a, connection["id"], {}, account=world.a.admin)
    answered = await _deliver(world, connection, secret, [_problem()])
    assert answered.status_code == 200  # never a 500
    row = (await _rows(world, world.a))["P-1"]
    assert (row.decision, row.refusal_code, row.work_item_id) == (
        "refused",
        "template_unusable",
        None,
    )


async def test_an_app_error_keeps_its_raise_site_code(
    world: World, monetx: FakeMonetX, entry: FakeEntry
) -> None:
    """Lane A's #660 review: the specific code is stored, never the class's coarse default."""
    del monetx
    entry.refuse_as_app_error = "incident_template_not_found"
    connection = await _connection(world, world.a)
    secret = await _secret(world, world.a, connection)
    await _policy_by_sql(world, world.a, connection["id"], {}, account=world.a.admin)
    await _deliver(world, connection, secret, [_problem()])
    row = (await _rows(world, world.a))["P-1"]
    assert (row.decision, row.refusal_code) == ("refused", "incident_template_not_found")


# --- catch-up -----------------------------------------------------------------------------------


async def test_catch_up_fills_a_missed_delivery_and_moves_the_cursor(
    world: World, monetx: FakeMonetX, entry: FakeEntry
) -> None:
    connection = await _connection(world, world.a)
    await _policy_by_sql(world, world.a, connection["id"], {}, account=world.a.admin)
    monetx.problems = [_problem(id="missed")]
    counts = await problems.catch_up(
        world.app.state.db, world.app.state.settings, world.a.tenant, uuid.UUID(connection["id"])
    )
    assert counts == {"created": 1}
    assert [c[1] for c in entry.calls] == ["missed"]
    since = datetime.fromisoformat(monetx.reads[-1][1]["since"])
    assert datetime.now(UTC) - since <= timedelta(days=7, minutes=1)  # never more than 7 days
    state = await world.sql(
        "SELECT problems_cursor, problems_read_at FROM monitoring_connections WHERE id = $1",
        uuid.UUID(connection["id"]),
    )
    assert state[0]["problems_cursor"] is not None


# --- policies -----------------------------------------------------------------------------------


async def test_enabling_needs_a_service_account_with_every_right(
    world: World, monetx: FakeMonetX
) -> None:
    del monetx
    connection = await _connection(world, world.a)
    path = f"{BASE}/{connection['id']}/policy"
    body = {"name": "Problems", "rules": {"template_id": str(uuid.uuid4())}, "enabled": True}
    person = await world.call(
        "POST", path, world.a, world.a.admin,
        json=body | {"service_account_id": str(world.a.admin)},
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )  # fmt: skip
    assert person.status_code == 422, person.text
    assert person.json()["errors"][0]["code"] == "monitoring_not_a_service_account"
    [account] = await seed_users(world.db, world.a.tenant, [{"user_type": "technician"}])
    await world.sql(
        "UPDATE users SET user_type = 'service', external_subject = NULL, email = NULL,"
        " can_sign_in = false WHERE tenant_id = $1 AND id = $2",
        world.a.tenant,
        account,
    )
    bare = await world.call(
        "POST", path, world.a, world.a.admin,
        json=body | {"service_account_id": str(account)},
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )  # fmt: skip
    assert bare.status_code == 422, bare.text
    problem = bare.json()["errors"][0]
    assert problem["code"] == "monitoring_service_account_rights"
    assert "incidents.create" in problem["params"]["rights"]
    off = await world.call(
        "POST", path, world.a, world.a.admin,
        json=body | {"enabled": False, "service_account_id": str(account)},
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )  # fmt: skip
    assert off.status_code == 201, off.text  # saved disabled; enabling waits for the rights


async def test_the_policy_holds_the_basic_scope_and_live_groups_of_this_tenant(
    world: World, monetx: FakeMonetX
) -> None:
    del monetx
    connection = await _connection(world, world.a)
    path = f"{BASE}/{connection['id']}/policy"

    async def post(rules: dict[str, Any]) -> httpx.Response:
        return await world.call(
            "POST", path, world.a, world.a.admin,
            json={"name": "Problems", "rules": rules},
            headers={"Idempotency-Key": uuid.uuid4().hex},
        )  # fmt: skip

    # D-194: screening and simulation are out of the API.
    screening: list[dict[str, Any]] = [
        {"min_severity": "critical"},
        {"kinds": ["hardware"]},
        {"ci_type_ids": []},
    ]
    for extra in screening:
        assert (await post(extra)).status_code == 422
    assert (await post({"priorities": {"critical": "p9"}})).status_code == 422
    simulate = await world.call("POST", f"{path}/simulate", world.a, world.a.admin, json={})
    assert simulate.status_code in {404, 405}
    # A group that isn't a live one of tenant A, including tenant B's, is refused by name.
    for group in (uuid.uuid4(), world.b.ga):
        refused = await post({"group_map": {"dc-1": str(group)}})
        assert refused.status_code == 422, refused.text
        assert refused.json()["errors"][0]["code"] == "group_not_found"
        fallback = await post({"fallback_group_id": str(group)})
        assert fallback.json()["errors"][0]["code"] == "group_not_found"
    made = await post(
        {
            "priorities": {"major": "p1"},
            "group_map": {"dc-1": str(world.a.ga)},
            "fallback_group_id": str(world.a.gb),
        }
    )
    assert made.status_code == 201, made.text
    rules = made.json()["rules"]
    assert rules["resolve_on_recovery"] is True  # D-194: on by default
    assert rules["group_map"] == {"dc-1": str(world.a.ga)}
    assert set(rules) == {
        "priorities",
        "group_map",
        "fallback_group_id",
        "template_id",
        "resolve_on_recovery",
    }


# --- tenant isolation (rule a) --------------------------------------------------------------------


@pytest.mark.parametrize("table", ["monitoring_policies", "monitoring_problems"])
async def test_tenant_b_neither_sees_nor_changes_tenant_as_rows(
    world: World, monetx: FakeMonetX, entry: FakeEntry, table: str
) -> None:
    del monetx, entry  # the stand-in must be registered
    connection = await _connection(world, world.a)
    secret = await _secret(world, world.a, connection)
    await _policy_by_sql(world, world.a, connection["id"], {}, account=world.a.admin)
    await _deliver(world, connection, secret, [_problem()])
    async with world.app.state.db.tenant_session(TenantContext(world.a.tenant)) as session:
        assert (await session.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one() > 0  # noqa: S608 - fixed table names
    async with world.app.state.db.tenant_session(TenantContext(world.b.tenant)) as session:
        seen = await session.execute(text(f"SELECT count(*) FROM {table}"))  # noqa: S608
        assert seen.scalar_one() == 0
        changed = await session.execute(
            text(f"UPDATE {table} SET updated_at = now() WHERE tenant_id = :a"),  # noqa: S608
            {"a": world.a.tenant},
        )
        assert changed.rowcount == 0


# --- rate limits ----------------------------------------------------------------------------------


@dataclass
class RefusingLimiter:
    """Counts every address-keyed hit and refuses them all."""

    groups: list[str] = field(default_factory=list)

    async def hit_address(self, group: str, address: str, limit: int, window: int) -> Decision:
        del address
        self.groups.append(group)
        return Decision(
            allowed=False, limit=limit, remaining=0, reset_seconds=window, window_seconds=window
        )


async def test_deliveries_are_limited_per_connection_and_per_address(
    world: World, monetx: FakeMonetX, entry: FakeEntry
) -> None:
    del monetx
    connection = await _connection(world, world.a)
    secret = await _secret(world, world.a, connection)
    limiter = RefusingLimiter()
    before = getattr(world.app.state, RATE_LIMITER_STATE, None)
    setattr(world.app.state, RATE_LIMITER_STATE, limiter)
    try:
        answered = await _deliver(world, connection, secret, [_problem()])
    finally:
        setattr(world.app.state, RATE_LIMITER_STATE, before)
    assert answered.status_code == 429, answered.text
    assert "monitoring_webhook_address" in limiter.groups  # the address is counted first
    assert entry.calls == []
