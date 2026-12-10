"""Licensing entries in the platform audit chain (WP-013 S2b, 0238; lane C's conditions).

- Who may call what: the app role only `platform_audit_licensing_append`; nobody the internal
  `platform_audit_write`; `platform_audit_append`'s grants are exactly 0213's.
- Strict details per code: the exact key set, typed values, never free text or a raw UID.
- One chain: entries from both definers verify together, and an altered licensing entry fails.
"""

import base64
import json
import os
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from sqlalchemy import text

from app.core.database import Database, create_engine
from app.modules.audit.domain.integrity import Problem
from app.modules.audit.infra.signing import LocalSigner
from app.modules.audit.service import platform_chain
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import World

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixtures, used by name

SIGNER = LocalSigner.from_config("test-key:" + base64.b64encode(os.urandom(32)).decode())
TRUSTED = {SIGNER.key_id: SIGNER.public_key}
HASH_A, HASH_B = "h:" + "ab" * 32, "h:" + "cd" * 32
INSTALLATION = str(uuid.uuid4())
IMPORTED = {
    "installation_id": INSTALLATION,
    "licence_id": "LIC-POC-2026-001",
    "key_id": "prod-2026",
    "expires": "2027-03-10",
}
EXECUTE_ACL = {
    "platform_audit_write": set(),
    "platform_audit_licensing_append": {"supportx_app"},
    "platform_audit_append": {"supportx_addresses", "supportx_platform_audit_writer"},
}


@pytest.fixture
async def job(world: World) -> AsyncIterator[Database]:
    database = Database(
        create_engine(world.db.addresses_url, application_name="tests", use_null_pool=True)
    )
    yield database
    await database.dispose()


async def _licensing(world: World, code: str, details: dict[str, Any]) -> int:
    async with world.app.state.db.platform_session() as session:
        seq = await session.scalar(
            text("SELECT platform_audit_licensing_append(:c, CAST(:d AS jsonb))"),
            {"c": code, "d": json.dumps(details)},
        )
    return int(seq)


async def test_each_functions_execute_list_is_exactly_as_ruled(world: World) -> None:
    rows = await world.sql(
        "SELECT p.proname,"
        " array_agg(CASE WHEN acl.grantee = 0 THEN 'PUBLIC' ELSE acl.grantee::regrole::text END)"
        "   FILTER (WHERE acl.grantee <> p.proowner AND acl.privilege_type = 'EXECUTE')"
        "   AS grantees"
        " FROM pg_proc p LEFT JOIN LATERAL aclexplode(p.proacl) acl ON true"
        " WHERE p.proname = ANY($1::text[]) GROUP BY p.proname",
        list(EXECUTE_ACL),
    )
    assert {r["proname"]: set(r["grantees"] or []) for r in rows} == EXECUTE_ACL


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT platform_audit_write('licensing.keystore_missing', 'licensing', '{}'::jsonb)",
        "SELECT platform_audit_append('identity.sign_in_client_drift', '{}'::jsonb)",
    ],
)
async def test_the_app_role_calls_only_the_licensing_definer(world: World, statement: str) -> None:
    async with world.app.state.db.platform_session() as session:
        with pytest.raises(Exception, match="permission denied"):
            await session.execute(text(statement))


async def test_the_address_job_cannot_write_licensing_entries(job: Database) -> None:
    async with job.platform_session() as session:
        with pytest.raises(Exception, match="permission denied"):
            await session.execute(
                text("SELECT platform_audit_licensing_append('licensing.keystore_missing', '{}')")
            )


@pytest.mark.parametrize(
    ("code", "details", "message"),
    [
        ("licensing.unknown", {"installation_id": INSTALLATION}, "unknown licensing code"),
        ("identity.sign_in_client_drift", {"source": "realm_job"}, "unknown licensing code"),
        ("licensing.keystore_missing", {}, "exactly the code's keys"),
        (
            "licensing.keystore_missing",
            {"installation_id": INSTALLATION, "note": "x"},
            "exactly the code's keys",
        ),
        ("licensing.keystore_missing", {"installation_id": "not-a-uuid"}, "value not allowed"),
        ("licensing.keystore_missing", {"installation_id": 7}, "value not allowed"),
        (
            "licensing.cluster_changed",
            {"installation_id": INSTALLATION, "from_hash": "6f0c1d2e-raw-uid", "to_hash": HASH_B},
            "value not allowed",
        ),
        (
            "licensing.licence_imported",
            {**IMPORTED, "licence_id": "a licence with spaces"},
            "value not allowed",
        ),
        ("licensing.licence_imported", {**IMPORTED, "expires": "10/03/2027"}, "value not allowed"),
    ],
)
async def test_the_licensing_definer_refuses_what_it_does_not_allow(
    world: World, code: str, details: dict[str, Any], message: str
) -> None:
    with pytest.raises(Exception, match=message):
        await _licensing(world, code, details)


async def test_both_definers_share_one_chain_and_it_verifies(world: World, job: Database) -> None:
    async with job.platform_session() as session:
        await platform_chain.append(
            session, "identity.sign_in_client_drift", {"source": "address_job", "keys": ["a"]}
        )
    imported = await _licensing(world, "licensing.licence_imported", IMPORTED)
    changed = await _licensing(
        world,
        "licensing.cluster_changed",
        {"installation_id": INSTALLATION, "from_hash": HASH_A, "to_hash": HASH_B},
    )
    assert changed == imported + 1
    # Lane C's #870 condition: a key that is not the recorded one is its own transition.
    mismatch = await _licensing(world, "licensing.key_mismatch", {"installation_id": INSTALLATION})
    assert mismatch == changed + 1
    async with world.app.state.db.platform_session() as session:
        kept, anchors = await platform_chain.rows(session), await platform_chain.anchors(session)
    assert platform_chain.verify_rows(kept, anchors, TRUSTED).finding is None
    modules = {r["seq"]: r["module"] for r in kept}
    assert {modules[imported], modules[changed], modules[mismatch]} == {"licensing"}


async def test_an_altered_licensing_entry_is_found(world: World) -> None:
    seq = await _licensing(world, "licensing.keystore_missing", {"installation_id": INSTALLATION})
    other = json.dumps({"installation_id": str(uuid.uuid4())})
    await world.sql(
        "UPDATE platform_audit_entries SET details = $2::jsonb WHERE seq = $1", seq, other
    )
    async with world.app.state.db.platform_session() as session:
        kept, anchors = await platform_chain.rows(session), await platform_chain.anchors(session)
    found = platform_chain.verify_rows(kept, anchors, TRUSTED).finding
    assert found is not None
    assert (found.seq, found.problem) == (seq, Problem.ENTRY_CHANGED)
    original = json.dumps({"installation_id": INSTALLATION})
    await world.sql(  # put it back for the other tests sharing this chain
        "UPDATE platform_audit_entries SET details = $2::jsonb WHERE seq = $1", seq, original
    )


async def test_no_runtime_role_can_create_in_schema_public(world: World) -> None:
    """The definers' `search_path = pg_catalog, public` is safe only while no runtime role can
    plant a function or operator in `public` (lane C)."""
    rows = await world.sql(
        "SELECT r AS role, has_schema_privilege(r, 'public', 'CREATE') AS can_create"
        " FROM unnest($1::text[]) AS r",
        ["supportx_app", "supportx_relay", "supportx_report", "supportx_addresses",
         "supportx_platform_audit_writer"],
    )  # fmt: skip
    assert {r["role"]: r["can_create"] for r in rows} == dict.fromkeys(
        ["supportx_app", "supportx_relay", "supportx_report", "supportx_addresses",
         "supportx_platform_audit_writer"],
        False,
    )  # fmt: skip
