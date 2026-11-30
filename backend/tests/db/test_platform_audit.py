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
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import text

from app.core.database import Database, create_engine
from app.modules.audit.domain.integrity import Problem
from app.modules.audit.domain.platform import PLATFORM_CHAIN_ID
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


async def test_anchor_before_purge_then_what_is_kept_still_verifies(
    world: World, job: Database
) -> None:
    first = await _append(job, RUN, {"mode": "cron", "outcome": "unchanged"})
    await _append(job, RUN, {"mode": "cron", "outcome": "unchanged"})
    last = await _append(job, RUN, {"mode": "cron", "outcome": "unchanged"})
    await world.sql(  # the old rows are past the retention (their hashes no longer matter)
        "UPDATE platform_audit_entries SET occurred_at = now() - interval '800 days'"
        " WHERE seq < $1",
        last,
    )
    async with world.app.state.db.platform_session() as session:
        assert await platform_chain.anchor(session, SIGNER, every=timedelta(0)) == last
        gone = await platform_chain.purge(session, now=datetime.now(UTC))
    assert gone >= last - first
    kept, anchors = await _kept(world)
    assert int(kept[0]["seq"]) == last
    assert platform_chain.verify_rows(kept, anchors, TRUSTED).finding is None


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
        "SELECT platform_audit_purge(now() - interval '400 days')",
    ):
        async with writer.platform_session() as session:
            with pytest.raises(Exception, match="permission denied"):
                await session.execute(text(statement))
