"""Tenant sign-in addresses (ADR-031, D-190): the consumer marks, the short job registers.

On real Postgres. The Keycloak side is `FakeKeycloak`: two clients' full representations in
memory. Deliveries go as the consumer worker makes them (a tenant transaction with the consumer's
claim); the job runs as `workers.sign_in_addresses` does (`run_job`, deploy then cron).

- D-190: the consumer never calls Keycloak; it only marks the tenant `pending`.
- (b): a run changes only the two address lists; a tampered client is refused, never written.
- (c): every run leaves one `sign_in_address_runs` row, even when it changes nothing.
- condition 1: the job's tables are tenant data under RLS (a cross-tenant test below).
- condition 3: a failed run shows on the tenant's state and counts towards `failing`.
"""

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import text

from app.core.config import Settings
from app.core.database import Database, create_engine
from app.core.tenancy import TenantContext
from app.modules.identity_access.domain import client_addresses as rules
from app.modules.identity_access.domain.client_addresses import CALLBACK_PATH, ClientBase
from app.modules.identity_access.service import client_addresses
from app.shared.events import Actor, EventEnvelope, claim
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import Org, World

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixtures, used by name

BASE = "support.example.test"


class FakeKeycloak:
    """Both clients' representations; every write kept; `tamper` changes a key on the next read."""

    def __init__(self, settings: Settings) -> None:
        self.reps: dict[str, dict[str, Any]] = {
            c.client_id: {
                "id": f"id-{c.client_id}",
                "clientId": c.client_id,
                **rules.SHIPPED_CLIENT_KEYS,
                "attributes": dict(rules.SHIPPED_CLIENT_ATTRIBUTES),
                "protocolMappers": [{"name": n} for n in sorted(rules.SHIPPED_MAPPERS)],
                "redirectUris": [c.base_url.rstrip("/") + "/*"],
                "webOrigins": [c.base_url.rstrip("/")],
            }
            for c in client_addresses.clients(settings)
        }
        self.writes: list[dict[str, Any]] = []
        self.down = False

    async def read(self, client_id: str) -> dict[str, Any]:
        if self.down:
            raise ConnectionError
        return dict(self.reps[client_id])

    async def write(self, representation: dict[str, Any]) -> None:
        self.writes.append(representation)
        self.reps[str(representation["clientId"])] = dict(representation)

    def uris(self, client_id: str) -> set[str]:
        return set(self.reps[client_id]["redirectUris"])


def _settings(world: World, *, base: str | None = BASE) -> Settings:
    settings: Settings = world.app.state.settings
    return settings.model_copy(
        update={
            "tenant_base_domain": base,
            "console_url": "https://support.example.test",
            "portal_url": "https://support.example.test/portal",
        }
    )


def _console(settings: Settings) -> ClientBase:
    return client_addresses.clients(settings)[0]


@pytest.fixture
def keycloak(world: World) -> FakeKeycloak:
    return FakeKeycloak(_settings(world))


def _job_database(world: World) -> Database:
    """The job's own login (condition 1): supportx_addresses, never supportx_app."""
    return Database(
        create_engine(world.db.addresses_url, application_name="tests", use_null_pool=True)
    )


async def _run(world: World, kc: FakeKeycloak | None, mode: str = "cron", *, later: int = 0) -> str:
    database = _job_database(world)
    try:
        result = await client_addresses.run_job(
            database,
            _settings(world),
            kc,
            mode=mode,
            now=datetime.now(UTC) + timedelta(hours=later),
        )
    finally:
        await database.dispose()
    await _audit_from_events(world)
    return result.outcome


async def _audit_from_events(world: World) -> None:
    """The worker's side: each result event becomes the tenant's own audit entry (app role)."""
    rows = await world.sql(
        "SELECT envelope FROM outbox_events WHERE event_type = $1 ORDER BY created_at",
        client_addresses.ADDRESSES_CHANGED,
    )
    for row in rows:
        envelope = EventEnvelope.model_validate_json(str(row["envelope"]))
        async with world.app.state.db.tenant_session(TenantContext(envelope.tenant_id)) as session:
            if await claim(session, client_addresses.ADDRESSES_AUDIT.name, envelope):
                await client_addresses.on_addresses_changed(envelope, session)


async def _state(world: World, org: Org) -> dict[str, Any]:
    rows = await world.sql(
        "SELECT outcome, failures, wanted_version, applied_version FROM sign_in_address_states"
        " WHERE tenant_id = $1",
        org.tenant,
    )
    return dict(rows[0]) if rows else {}


async def _runs(world: World) -> int:
    rows = await world.sql("SELECT count(*) AS n FROM sign_in_address_runs")
    return int(rows[0]["n"])


async def _domain(
    world: World, org: Org, host: str, status: str = "verified", *, removed: bool = False
) -> uuid.UUID:
    domain_id = uuid.uuid4()
    await world.sql(
        "INSERT INTO tenant_domains (id, tenant_id, host, status, verify_token, deleted_at)"
        " VALUES ($1, $2, $3, $4, 't', CASE WHEN $5 THEN now() END)",
        domain_id,
        org.tenant,
        host,
        status,
        removed,
    )
    return domain_id


def _event(org: Org, domain_id: uuid.UUID, change: str) -> EventEnvelope:
    return EventEnvelope(
        event_id=uuid.uuid4(),
        event_type="organization.domain.changed",
        schema_version=1,
        tenant_id=org.tenant,
        actor=Actor.system("tests"),
        occurred_at=datetime.now(UTC),
        aggregate_type="tenant_domain",
        aggregate_id=str(domain_id),
        payload={"domain_id": str(domain_id), "change": change},
    )


async def _deliver(world: World, envelope: EventEnvelope) -> bool:
    """One delivery as the consumer worker makes it (False: already processed)."""
    database = Database(
        create_engine(world.db.app_url, application_name="tests", use_null_pool=True)
    )
    try:
        async with database.tenant_session(TenantContext(envelope.tenant_id)) as session:
            if not await claim(session, client_addresses.CLIENT_ADDRESSES.name, envelope):
                return False
            await client_addresses.on_address_event(envelope, session)
        return True
    finally:
        await database.dispose()


async def _slug(world: World, org: Org) -> str:
    rows = await world.sql("SELECT slug FROM tenants WHERE id = $1", org.tenant)
    return str(rows[0]["slug"])


def _host() -> str:
    return f"help-{uuid.uuid4().hex[:8]}.example.test"


async def _audits(world: World, org: Org) -> list[dict[str, Any]]:
    rows = await world.sql(
        "SELECT details FROM audit_entries WHERE tenant_id = $1 AND action = $2",
        org.tenant,
        client_addresses.ACTION,
    )
    return [dict(r) for r in rows]


async def test_the_consumer_only_marks_the_tenant_pending(
    world: World, keycloak: FakeKeycloak
) -> None:
    """D-190: no Keycloak call from the worker, only the wanted version and a live event."""
    a = world.a
    domain_id = await _domain(world, a, _host())
    before = (await _state(world, a)).get("wanted_version", 0)
    assert await _deliver(world, _event(a, domain_id, "verified"))
    state = await _state(world, a)
    assert state["outcome"] == "pending"
    assert state["wanted_version"] == before + 1
    assert keycloak.writes == []


async def test_a_run_registers_a_verified_domain_audits_it_and_shows_registered(
    world: World, keycloak: FakeKeycloak
) -> None:
    a = world.a
    host = _host()
    await _domain(world, a, host)
    assert await _deliver(world, _event(a, uuid.uuid4(), "verified"))
    assert await _run(world, keycloak, "deploy") in {"applied", "unchanged"}
    settings = _settings(world)
    assert _console(settings).callback(host) in keycloak.uris(settings.oidc_console_client_id)
    assert (await _state(world, a))["outcome"] == "registered"
    rows = await world.sql(
        "SELECT entry FROM sign_in_address_registrations WHERE tenant_id = $1 AND host = $2"
        " AND deleted_at IS NULL",
        a.tenant,
        host,
    )
    assert len(rows) == 4  # callback and origin on both clients
    audits = await world.sql(
        "SELECT 1 FROM audit_entries WHERE tenant_id = $1 AND action = $2",
        a.tenant,
        client_addresses.ACTION,
    )
    assert audits
    # Only the two lists ever changed on the client.
    for written in keycloak.writes:
        assert rules.other_keys_changed(keycloak.reps[str(written["clientId"])], written) == []


async def test_an_unverified_domain_is_never_registered(
    world: World, keycloak: FakeKeycloak
) -> None:
    a = world.a
    host = _host()
    await _domain(world, a, host, status="pending")
    await _run(world, keycloak, "deploy")
    settings = _settings(world)
    assert _console(settings).callback(host) not in keycloak.uris(settings.oidc_console_client_id)


async def test_a_removed_domain_goes_but_an_operators_own_entry_stays(
    world: World, keycloak: FakeKeycloak
) -> None:
    a = world.a
    settings = _settings(world)
    cid = settings.oidc_console_client_id
    host = _host()
    domain_id = await _domain(world, a, host)
    await _run(world, keycloak, "deploy")
    assert _console(settings).callback(host) in keycloak.uris(cid)
    operator = _console(settings).callback(_host())  # same shape, never registered by the job
    keycloak.reps[cid]["redirectUris"] = [*keycloak.reps[cid]["redirectUris"], operator]
    await world.sql(
        "UPDATE tenant_domains SET deleted_at = now() WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        domain_id,
    )
    assert await _deliver(world, _event(a, domain_id, "removed"))
    assert await _run(world, keycloak) == "applied"
    assert _console(settings).callback(host) not in keycloak.uris(cid)
    assert operator in keycloak.uris(cid)


async def test_a_tampered_client_is_refused_and_never_written(
    world: World, keycloak: FakeKeycloak
) -> None:
    """Lane C: drift from the shipped settings stops writes; the tenant sees `drift`; audited."""
    a = world.a
    await _run(world, keycloak, "deploy")
    settings = _settings(world)
    keycloak.reps[settings.oidc_console_client_id]["publicClient"] = True
    await _domain(world, a, _host())
    assert await _deliver(world, _event(a, uuid.uuid4(), "verified"))
    writes = len(keycloak.writes)
    assert await _run(world, keycloak) == "drift"
    assert len(keycloak.writes) == writes
    assert (await _state(world, a))["outcome"] == "drift"
    drift = await world.sql(
        "SELECT details FROM platform_audit_entries WHERE action = 'identity.sign_in_client_drift'"
        " ORDER BY seq DESC LIMIT 1"
    )
    assert "publicClient" in str(drift[0]["details"])  # key names only, never values


async def test_keycloak_down_marks_failed_and_counts_towards_failing(
    world: World, keycloak: FakeKeycloak
) -> None:
    a = world.a
    await _run(world, keycloak, "deploy")
    await _domain(world, a, _host())
    assert await _deliver(world, _event(a, uuid.uuid4(), "verified"))
    keycloak.down = True
    for _ in range(rules.FAILING_AFTER):
        assert await _run(world, keycloak) == "failed"
    state = await _state(world, a)
    assert (state["outcome"], state["failures"]) == ("failed", rules.FAILING_AFTER)
    events = await world.sql(
        "SELECT envelope->'payload' AS p FROM outbox_events WHERE tenant_id = $1"
        " AND event_type = 'identity_access.sign_in_addresses.changed' ORDER BY created_at DESC"
        " LIMIT 1",
        a.tenant,
    )
    assert '"failing": true' in str(events[0]["p"])
    keycloak.down = False
    assert await _run(world, keycloak) == "applied"
    assert (await _state(world, a))["failures"] == 0


async def test_without_a_secret_the_run_fails_visibly(world: World) -> None:
    a = world.a
    await _domain(world, a, _host())
    assert await _deliver(world, _event(a, uuid.uuid4(), "verified"))
    assert await _run(world, None) == "failed"
    assert (await _state(world, a))["outcome"] == "failed"


async def test_every_run_is_recorded_even_when_nothing_changed(
    world: World, keycloak: FakeKeycloak
) -> None:
    """D-190 (c): every run is audited in the platform chain (ADR-054); quiet ones skip Keycloak."""
    await _run(world, keycloak, "deploy")
    before = await _runs(world)
    audited = await world.sql(
        "SELECT count(*) AS n FROM platform_audit_entries"
        " WHERE action = 'identity.sign_in_addresses_run'"
    )
    reads_before = len(keycloak.writes)
    assert await _run(world, keycloak) == "unchanged"
    assert await _runs(world) == before + 1
    after = await world.sql(
        "SELECT count(*) AS n FROM platform_audit_entries"
        " WHERE action = 'identity.sign_in_addresses_run'"
    )
    assert after[0]["n"] == audited[0]["n"] + 1
    assert len(keycloak.writes) == reads_before


async def test_one_tenants_state_and_registrations_are_hidden_from_another(
    world: World, keycloak: FakeKeycloak
) -> None:
    """Condition 1: the job's tables are tenant data under RLS."""
    a, b = world.a, world.b
    await _domain(world, a, _host())
    assert await _deliver(world, _event(a, uuid.uuid4(), "verified"))
    await _run(world, keycloak, "deploy")
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        seen = await session.scalar(
            text("SELECT count(*) FROM sign_in_address_states WHERE tenant_id = :t"),
            {"t": a.tenant},
        )
        assert seen == 0
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        with pytest.raises(Exception, match="permission denied"):  # no app grant at all
            await session.execute(text("SELECT count(*) FROM sign_in_address_registrations"))
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        with pytest.raises(Exception, match="row-level security"):
            await session.execute(
                text("INSERT INTO sign_in_address_states (tenant_id) VALUES (:t)"),
                {"t": a.tenant},
            )


async def test_the_callback_path_matches_the_sign_in() -> None:
    from app.modules.identity_access.service.auth import (  # noqa: PLC0415 - the one constant
        CALLBACK_PATH as SIGN_IN_CALLBACK,
    )

    assert CALLBACK_PATH == SIGN_IN_CALLBACK


# --- condition 1: the job's own role --------------------------------------------------------


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT count(*) FROM users",
        "SELECT count(*) FROM tenants",
        "SELECT count(*) FROM tenant_domains",
        "SELECT count(*) FROM sign_in_address_states",
        "SELECT count(*) FROM sign_in_address_registrations",
        "SELECT count(*) FROM outbox_events",
        "SELECT count(*) FROM audit_entries",
        "SELECT count(*) FROM platform_audit_entries",
        "UPDATE sign_in_address_states SET failures = 0",
        "DELETE FROM sign_in_address_registrations",
    ],
)
async def test_the_job_role_reaches_no_business_table(world: World, statement: str) -> None:
    """Logged in as supportx_addresses: every table read or write outside its definers refused."""
    database = _job_database(world)
    try:
        async with database.platform_session() as session:
            with pytest.raises(Exception, match="permission denied"):
                await session.execute(text(statement))
    finally:
        await database.dispose()


async def test_the_job_role_reads_tenants_only_through_its_definer(
    world: World, keycloak: FakeKeycloak
) -> None:
    """organization's definer answers every tenant, each with only its own hosts (#655: the
    migrator's maintenance policy once let one tenant's hosts into every row)."""
    a, b = world.a, world.b
    host = _host()
    await _domain(world, a, host)
    database = _job_database(world)
    try:
        async with database.platform_session() as session:
            rows = (
                (await session.execute(text("SELECT * FROM organization_sign_in_hosts()")))
                .mappings()
                .all()
            )
            assert await session.scalar(text("SELECT count(*) FROM sign_in_address_runs")) >= 0
            with pytest.raises(Exception, match="permission denied"):
                await session.execute(text("SELECT audit_tenant_ids()"))  # not its function
    finally:
        await database.dispose()
    by_tenant = {r["tenant_id"]: r for r in rows}
    assert host in by_tenant[a.tenant]["verified_hosts"]
    assert host not in (by_tenant[b.tenant]["verified_hosts"] or [])
    del keycloak


async def test_the_recording_definer_refuses_what_it_does_not_know(world: World) -> None:
    database = _job_database(world)
    try:
        for phase, state in (("rewrite", "registered"), ("result", "hacked")):
            async with database.platform_session() as session:
                with pytest.raises(Exception, match="sign_in_record"):
                    await session.execute(
                        text(
                            "SELECT sign_in_record(:p, :t, :s, 1, '[]'::jsonb, '[]'::jsonb,"
                            " gen_random_uuid(), NULL)"
                        ),
                        {"p": phase, "t": world.a.tenant, "s": state},
                    )
    finally:
        await database.dispose()


async def test_an_unexpected_failure_is_recorded_as_internal_error_never_its_text(
    world: World, keycloak: FakeKeycloak
) -> None:
    """Lane B: a run's reason is a closed code; an exception's name or message never reaches the
    run record or the platform chain."""
    await _run(world, keycloak, "deploy")
    await _domain(world, world.a, _host())
    assert await _deliver(world, _event(world.a, uuid.uuid4(), "verified"))

    async def boom(client_id: str) -> dict[str, Any]:
        del client_id
        msg = "boom-with-a-detail-that-must-not-leak"
        raise RuntimeError(msg)

    keycloak.read = boom  # type: ignore[method-assign]  # a fake that fails unexpectedly
    assert await _run(world, keycloak) == "failed"
    run = await world.sql(
        "SELECT details FROM sign_in_address_runs ORDER BY created_at DESC LIMIT 1"
    )
    audited = await world.sql(
        "SELECT details FROM platform_audit_entries"
        " WHERE action = 'identity.sign_in_addresses_run' ORDER BY seq DESC LIMIT 1"
    )
    for row in (run[0], audited[0]):
        assert '"internal_error"' in str(row["details"])
        assert "boom" not in str(row["details"])
        assert "RuntimeError" not in str(row["details"])


async def test_every_tenant_reading_definer_keeps_tenants_apart(
    world: World, keycloak: FakeKeycloak
) -> None:
    """Lane C: one two-tenant test per definer (the migrator's maintenance policies are USING
    (true), so only the definer's own tenant filter keeps rows apart)."""
    a, b = world.a, world.b
    host = _host()
    await _domain(world, a, host)
    assert await _deliver(world, _event(a, uuid.uuid4(), "verified"))
    await _run(world, keycloak, "deploy")
    b_before = await _state(world, b)
    database = _job_database(world)
    try:
        async with database.platform_session() as session:
            hosts = {
                r["tenant_id"]: r
                for r in (await session.execute(text("SELECT * FROM organization_sign_in_hosts()")))
                .mappings()
                .all()
            }
            states = {
                r["tenant_id"]: r
                for r in (await session.execute(text("SELECT * FROM sign_in_job_state()")))
                .mappings()
                .all()
            }
        async with database.platform_session() as session:
            await session.execute(
                text(
                    "SELECT sign_in_record('result', :t, 'failed', 1, '[]'::jsonb, '[]'::jsonb,"
                    " gen_random_uuid(), NULL)"
                ),
                {"t": b.tenant},
            )
    finally:
        await database.dispose()
    assert host in hosts[a.tenant]["verified_hosts"]
    assert host not in (hosts[b.tenant]["verified_hosts"] or [])
    a_entries = {e for es in (states[a.tenant]["registered"] or {}).values() for e in es}
    b_entries = {e for es in (states[b.tenant]["registered"] or {}).values() for e in es}
    assert any(host in e for e in a_entries)
    assert not any(host in e for e in b_entries)
    assert (await _state(world, a))["outcome"] == "registered"  # b's result never touched a's
    assert (await _state(world, b))["failures"] == b_before.get("failures", 0) + 1


async def test_the_recording_definer_refuses_another_tenants_host(world: World) -> None:
    """Lane C: RECORD takes only p_tenant's own hosts (a verified domain, or its slug host)."""
    a, b = world.a, world.b
    theirs = _host()
    await _domain(world, b, theirs)  # verified, but b's
    entry = {
        "client_id": "supportx-console", "kind": "web_origin",
        "entry": f"https://{theirs}", "host": theirs,
    }  # fmt: skip
    database = _job_database(world)
    try:
        async with database.platform_session() as session:
            with pytest.raises(Exception, match="not this tenant"):
                await session.execute(
                    text(
                        "SELECT sign_in_record('register', :t, 'pending', 1,"
                        " CAST(:added AS jsonb), '[]'::jsonb, gen_random_uuid(), :base)"
                    ),
                    {"t": a.tenant, "added": json.dumps([entry]), "base": BASE},
                )
        mine = await _slug(world, a)
        own = {**entry, "entry": f"https://{mine}.{BASE}", "host": f"{mine}.{BASE}"}
        async with database.platform_session() as session:  # its own slug host is accepted
            await session.execute(
                text(
                    "SELECT sign_in_record('register', :t, 'pending', 1,"
                    " CAST(:added AS jsonb), '[]'::jsonb, gen_random_uuid(), :base)"
                ),
                {"t": a.tenant, "added": json.dumps([own]), "base": BASE},
            )
    finally:
        await database.dispose()


async def test_the_definers_envelope_is_a_valid_event(world: World, keycloak: FakeKeycloak) -> None:
    """Lane C: RECORD builds its outbox envelope in SQL; the Python models must accept it."""
    from app.modules.identity_access.events import SignInAddressesChanged  # noqa: PLC0415

    await _domain(world, world.a, _host())
    assert await _deliver(world, _event(world.a, uuid.uuid4(), "verified"))
    await _run(world, keycloak, "deploy")
    rows = await world.sql(
        "SELECT envelope FROM outbox_events WHERE tenant_id = $1 AND event_type = $2"
        " AND envelope->'actor'->>'type' = 'system' ORDER BY created_at DESC LIMIT 1",
        world.a.tenant,
        client_addresses.ADDRESSES_CHANGED,
    )
    envelope = EventEnvelope.model_validate_json(str(rows[0]["envelope"]))
    event = SignInAddressesChanged.model_validate(envelope.payload)
    assert envelope.event_type == SignInAddressesChanged.event_type
    assert envelope.schema_version == SignInAddressesChanged.schema_version
    assert event.tenant_id == world.a.tenant


# --- the job's health, for the consumer worker's gauge (WP-014b) ----------------------------------


async def _health(world: World) -> client_addresses.JobHealth:
    """Read as the consumer worker does: the app role, never the job's credential (D-190)."""
    database = Database(
        create_engine(world.db.app_url, application_name="tests", use_null_pool=True)
    )
    try:
        return await client_addresses.job_health(database)
    finally:
        await database.dispose()


async def test_the_health_read_counts_failing_tenants(world: World, keycloak: FakeKeycloak) -> None:
    """A count only: three failed runs make tenant a failing; recovery lowers the count."""
    a = world.a
    await _run(world, keycloak, "deploy")
    await _domain(world, a, _host())
    assert await _deliver(world, _event(a, uuid.uuid4(), "verified"))
    keycloak.down = True
    for _ in range(rules.FAILING_AFTER):
        assert await _run(world, keycloak) == "failed"
    failing = await _health(world)
    assert failing.failing_tenants >= 1  # tenant a, maybe others of the shared world

    keycloak.down = False
    assert await _run(world, keycloak) == "applied"
    back = await _health(world)
    assert back.failing_tenants <= failing.failing_tenants - 1


async def test_the_health_read_needs_no_access_to_the_jobs_run_table(world: World) -> None:
    """D-190: the run table stays the job's own; the read goes through RLS only."""
    database = Database(
        create_engine(world.db.app_url, application_name="tests", use_null_pool=True)
    )
    try:
        with pytest.raises(Exception, match="permission denied"):  # no app grant (D-190)
            async with database.platform_session() as session:
                await session.execute(text("SELECT count(*) FROM sign_in_address_runs"))
        health = await client_addresses.job_health(database)
    finally:
        await database.dispose()
    assert health.failing_tenants >= 0
