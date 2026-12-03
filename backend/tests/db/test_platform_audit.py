"""The platform audit chain (ADR-054) on real Postgres: lane C's and the coordinator's conditions.

- 1, 3: no role holds a grant on the chain: the app role is refused SELECT, INSERT, UPDATE and
  DELETE; the address job's role only appends, through the definer.
- 2: the definer computes everything; an unknown code, a key not allowed for the code, a value
  outside the alphabet, a non-count number, a long list or oversized details are refused.
- Concurrent appends never fork the chain (the tenant chain's advisory lock).
- Its hashes are domain/integrity.py's, byte for byte; a tampered row is found, and a tenant
  chain's verification is unaffected.
- 5: anchor before purge, then verification of what's kept still passes.
- 4: the chain's ID can never be a tenant's.
"""

import asyncio
import base64
import json
import os
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import text

from app.core.database import Database, create_engine
from app.modules.audit.domain.integrity import Problem
from app.modules.audit.domain.platform import PLATFORM_CHAIN_ID, PLATFORM_RETENTION_DAYS
from app.modules.audit.infra.signing import LocalSigner
from app.modules.audit.service import platform_chain
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import World

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixtures, used by name

RUN = "identity.sign_in_addresses_run"
SIGNER = LocalSigner.from_config("test-key:" + base64.b64encode(os.urandom(32)).decode())
TRUSTED = {SIGNER.key_id: SIGNER.public_key}


@pytest.fixture
async def job(world: World) -> AsyncIterator[Database]:
    database = Database(
        create_engine(world.db.addresses_url, application_name="tests", use_null_pool=True)
    )
    yield database
    await database.dispose()


async def _append(database: Database, code: str, details: dict[str, object]) -> int:
    async with database.platform_session() as session:
        return await platform_chain.append(session, code, details)


async def _kept(world: World) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    async with world.app.state.db.platform_session() as session:
        return await platform_chain.rows(session), await platform_chain.anchors(session)


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT count(*) FROM platform_audit_entries",
        f"INSERT INTO platform_audit_entries (chain_id) VALUES ('{PLATFORM_CHAIN_ID}')",  # noqa: S608 - a constant
        "UPDATE platform_audit_entries SET action = 'x'",
        "DELETE FROM platform_audit_entries",
        "SELECT count(*) FROM platform_audit_anchors",
    ],
)
async def test_no_role_touches_the_chain_but_through_its_definers(
    world: World, job: Database, statement: str
) -> None:
    for database in (world.app.state.db, job):  # the app role, and the job's own
        async with database.platform_session() as session:
            with pytest.raises(Exception, match="permission denied"):
                await session.execute(text(statement))


async def test_the_app_role_cannot_append(world: World) -> None:
    async with world.app.state.db.platform_session() as session:
        with pytest.raises(Exception, match="permission denied"):
            await session.execute(text("SELECT platform_audit_append('x', '{}'::jsonb)"))


@pytest.mark.parametrize(
    ("code", "details", "message"),
    [
        ("identity.not_a_code", {"mode": "cron"}, "unknown code"),
        (RUN, {"tenant_name": "Acme"}, "key not allowed"),
        (RUN, {"reason": "a person's name, with spaces"}, "value not allowed"),
        (RUN, {"added": 1.5}, "counts only"),
        (RUN, {"clients": ["a"] * 51}, "list too long"),
        (RUN, {"reason": "x" * 254}, "value not allowed"),
        (RUN, {"reason": "ConnectionError"}, "reason not allowed"),  # never an exception's name
        (RUN, {"reason": "internal-error"}, "reason not allowed"),
        (RUN, {"mode": "manual"}, "mode not allowed"),
        (RUN, {"outcome": "exploded"}, "outcome not allowed"),
        ("identity.sign_in_client_drift", {"source": "someone"}, "source not allowed"),
        ("identity.sign_in_client_drift", {"keys": [{"nested": True}]}, "list value"),
    ],
)
async def test_the_definer_refuses_what_it_does_not_allow(
    job: Database, code: str, details: dict[str, object], message: str
) -> None:
    async with job.platform_session() as session:
        with pytest.raises(Exception, match=message):
            await session.execute(
                text("SELECT platform_audit_append(:c, CAST(:d AS jsonb))"),
                {"c": code, "d": json.dumps(details)},
            )


async def test_entries_hash_as_the_tenant_chain_does_and_concurrent_appends_never_fork(
    world: World, job: Database
) -> None:
    await asyncio.gather(
        *(
            _append(job, RUN, {"mode": "cron", "outcome": "unchanged", "tenants": i})
            for i in range(8)
        )
    )
    kept, anchors = await _kept(world)
    seqs = [int(r["seq"]) for r in kept]
    assert seqs == list(range(seqs[0], seqs[0] + len(seqs)))  # no gap, no fork
    result = platform_chain.verify_rows(kept, anchors, TRUSTED)
    assert result.finding is None  # every entry and chain hash is integrity.py's, byte for byte
    assert result.checked == len(kept)


async def test_a_tampered_row_is_found_and_a_tenant_chain_is_unaffected(
    world: World, job: Database
) -> None:
    seq = await _append(job, RUN, {"mode": "cron", "outcome": "applied", "added": 2})
    await world.sql(
        "UPDATE platform_audit_entries SET details = details || '{\"added\": 0}'::jsonb"
        " WHERE seq = $1",
        seq,
    )
    kept, anchors = await _kept(world)
    found = platform_chain.verify_rows(kept, anchors, TRUSTED).finding
    assert found is not None
    assert (found.seq, found.problem) == (seq, Problem.ENTRY_CHANGED)
    from app.core.tenancy import TenantContext  # noqa: PLC0415 - only this test
    from app.modules.audit.service.integrity import verify  # noqa: PLC0415

    async with world.app.state.db.tenant_session(TenantContext(world.a.tenant)) as session:
        tenant = await verify(
            session, kind="weekly", trusted_keys={}, unsealed_limit=timedelta(days=3650)
        )
    assert tenant.status == "passed"
    await world.sql(  # put it back for the other tests sharing this chain
        "UPDATE platform_audit_entries SET details = details || '{\"added\": 2}'::jsonb"
        " WHERE seq = $1",
        seq,
    )


async def _anchor(world: World) -> int | None:
    async with world.app.state.db.platform_session() as session:
        return await platform_chain.anchor(session, SIGNER, every=timedelta(0))


async def _purge(world: World) -> int:
    async with world.app.state.db.platform_session() as session:
        return await platform_chain.purge(session)


async def _age(world: World, through: int, days: int) -> None:
    """Back-date when rows were stored (created_at isn't hashed): the retention test's clock."""
    await world.sql(
        "UPDATE platform_audit_entries SET created_at = now() - make_interval(days => $2)"
        " WHERE seq <= $1",
        through,
        days,
    )


async def _two_anchors(world: World, job: Database) -> tuple[int, int]:
    """Rows, an anchor, more rows, a newer anchor: (the older anchor's seq, the newest's)."""
    for _ in range(3):
        await _append(job, RUN, {"mode": "cron", "outcome": "unchanged"})
    older = await _anchor(world)
    for _ in range(2):
        await _append(job, RUN, {"mode": "cron", "outcome": "unchanged"})
    newest = await _anchor(world)
    assert older is not None
    assert newest is not None
    return older, newest


async def test_the_purge_floor_is_the_configured_retention(world: World, job: Database) -> None:
    """Lane C: 30 days, or anything short of the retention, never purges (the app can't pass a
    cut-off: the definer takes none)."""
    older, _newest = await _two_anchors(world, job)
    await _age(world, older - 1, PLATFORM_RETENTION_DAYS - 1)
    before = len((await _kept(world))[0])
    assert await _purge(world) == 0
    assert len((await _kept(world))[0]) == before


async def test_a_purge_is_recorded_first_and_never_takes_the_newest_anchored_segment(
    world: World, job: Database
) -> None:
    older, newest = await _two_anchors(world, job)
    await _age(world, older - 1, PLATFORM_RETENTION_DAYS + 30)
    gone = await _purge(world)
    assert gone >= 1
    kept, anchors = await _kept(world)
    assert int(kept[0]["seq"]) == older  # from the older anchor on: the newest segment stays
    assert newest in {int(r["seq"]) for r in kept}
    [purged] = [r for r in kept if r["action"] == "platform_audit.purged"][-1:]
    assert purged["details"]["count"] == gone
    assert purged["details"]["through_seq"] == older - 1
    assert platform_chain.verify_rows(kept, anchors, TRUSTED).finding is None


async def test_a_purge_refuses_rows_that_do_not_verify(world: World, job: Database) -> None:
    older, _newest = await _two_anchors(world, job)
    await _age(world, older - 1, PLATFORM_RETENTION_DAYS + 30)
    await world.sql(
        "UPDATE platform_audit_entries SET details = details || '{\"tenants\": 999}'::jsonb"
        " WHERE seq = $1",
        older - 1,
    )
    before = len((await _kept(world))[0])
    with pytest.raises(Exception, match="does not verify"):
        await _purge(world)
    assert len((await _kept(world))[0]) == before  # nothing purged, nothing appended
    await world.sql(  # put it back for the tests after this one
        "UPDATE platform_audit_entries SET details = details - 'tenants' WHERE seq = $1",
        older - 1,
    )


async def test_the_platform_chain_id_is_never_a_tenants(world: World) -> None:
    rows = await world.sql(
        "SELECT pg_get_constraintdef(oid) AS def FROM pg_constraint"
        " WHERE conname = 'ck_tenants_not_platform_chain'"
    )
    assert str(PLATFORM_CHAIN_ID) in str(rows[0]["def"])


@pytest.fixture
async def writer(world: World) -> AsyncIterator[Database]:
    """The realm Job's own role (ADR-054): EXECUTE on the append definer only."""
    database = Database(
        create_engine(
            world.db.platform_audit_writer_url, application_name="tests", use_null_pool=True
        )
    )
    yield database
    await database.dispose()


async def test_the_realm_jobs_role_only_appends(writer: Database) -> None:
    seq = await _append(
        writer,
        "identity.sign_in_client_drift",
        {"source": "realm_job", "client_id": "supportx-console", "keys": ["publicClient"]},
    )
    assert seq >= 1
    for statement in (
        "SELECT count(*) FROM platform_audit_entries",
        "SELECT count(*) FROM tenants",
        "SELECT count(*) FROM tenant_domains",
        "SELECT count(*) FROM sign_in_address_states",
        "SELECT count(*) FROM sign_in_address_runs",
        "SELECT * FROM organization_sign_in_hosts()",
        "SELECT * FROM sign_in_job_state()",
        "SELECT * FROM platform_audit_rows(0, 10)",
        "SELECT platform_audit_purge()",
    ):
        async with writer.platform_session() as session:
            with pytest.raises(Exception, match="permission denied"):
                await session.execute(text(statement))


# The exact EXECUTE list of every 0213 definer (lane C: an ACL is a policy, so it's pinned).
EXECUTE_ACL = {
    "organization_sign_in_hosts": {"supportx_addresses"},
    "sign_in_job_state": {"supportx_addresses"},
    "sign_in_record": {"supportx_addresses"},
    "platform_audit_append": {"supportx_addresses", "supportx_platform_audit_writer"},
    "platform_audit_head": {"supportx_app"},
    "platform_audit_rows": {"supportx_app"},
    "platform_audit_anchors": {"supportx_app"},
    "platform_audit_store_anchor": {"supportx_app"},
    "platform_audit_purge": {"supportx_app"},
}


async def test_each_definers_execute_list_is_exactly_as_ruled(world: World) -> None:
    rows = await world.sql(
        "SELECT p.proname,"
        " array_agg(CASE WHEN acl.grantee = 0 THEN 'PUBLIC' ELSE acl.grantee::regrole::text END)"
        "   FILTER (WHERE acl.grantee <> p.proowner AND acl.privilege_type = 'EXECUTE')"
        "   AS grantees"
        " FROM pg_proc p LEFT JOIN LATERAL aclexplode(p.proacl) acl ON true"
        " WHERE p.proname = ANY($1::text[]) GROUP BY p.proname",
        list(EXECUTE_ACL),
    )
    found = {r["proname"]: set(r["grantees"] or []) for r in rows}
    assert found == EXECUTE_ACL


async def test_the_runs_table_holds_no_tenant_data(world: World) -> None:
    """restrict_table_to_role's policy is USING (true): only for a table with no tenant data."""
    rows = await world.sql(
        "SELECT column_name FROM information_schema.columns WHERE table_name = $1",
        "sign_in_address_runs",
    )
    columns = {r["column_name"] for r in rows}
    assert columns
    assert not columns & {"tenant_id", "host", "hosts", "entry", "entries"}


async def _retention(world: World, days: object) -> None:
    """The configured platform retention (migrator-owned; set here as the superuser)."""
    await world.sql("DELETE FROM platform_audit_settings")
    if days != "none":
        await world.sql("INSERT INTO platform_audit_settings (retention_days) VALUES ($1)", days)


async def test_a_longer_configured_retention_keeps_rows_the_floor_would_purge(
    world: World, job: Database
) -> None:
    """The coordinator: max(400 days, the configured retention), read inside the definer."""
    older, _newest = await _two_anchors(world, job)
    await _age(world, older - 1, 450)
    try:
        await _retention(world, 500)
        before = len((await _kept(world))[0])
        assert await _purge(world) == 0  # 450 days old, but kept for 500
        assert len((await _kept(world))[0]) == before
        await _retention(world, "none")
        assert await _purge(world) >= 1  # no setting: the 400-day floor
    finally:
        await _retention(world, "none")


@pytest.mark.parametrize("configured", [0, None, -2147483648, 1])
async def test_a_setting_can_never_lower_the_floor(
    world: World, job: Database, configured: int | None
) -> None:
    """Lane C: 0, NULL, the largest negative or a tiny value all give exactly 400 days."""
    older, _newest = await _two_anchors(world, job)
    await _age(world, older - 1, PLATFORM_RETENTION_DAYS - 1)
    try:
        await _retention(world, configured)
        before = len((await _kept(world))[0])
        assert await _purge(world) == 0  # 399 days old: never sooner than 400
        assert len((await _kept(world))[0]) == before
    finally:
        await _retention(world, "none")
