"""The licence state (WP-013 S2b-3; 0242): a definer-only platform table, one row.

- The app role can't read or write `licence_state` directly, only through its three definers.
- The definers take no tenant input, and the table has no tenant column.
- The document's SHA-256 is computed by the definer from the bytes (lane C's condition 4), the
  document is capped at 64 KB, and the stamp, state and reasons are checked.
- Storing a document leaves the decision alone and the other way round (one row, two writers).
"""

import hashlib
import uuid
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import text

from app.core.tenancy import TenantContext
from app.modules.licensing.infra import licence_state as repository
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import World

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixtures, used by name

STAMP = "2027-01-05|LIC-2027-00418|" + "b" * 64
DOCUMENT = b'{"licence_id": "LIC-2027-00418", "signature": "made-up"}'
EXECUTE_ACL = {
    "licence_state_get": {"supportx_app"},
    "licence_state_put_document": {"supportx_app"},
    "licence_state_put_decision": {"supportx_app"},
}


@pytest.fixture
async def clean(world: World) -> AsyncIterator[None]:
    """One row per database: each test starts and ends without it (superuser)."""
    await world.sql("DELETE FROM licence_state")
    yield
    await world.sql("DELETE FROM licence_state")


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT count(*) FROM licence_state",
        "INSERT INTO licence_state (singleton) VALUES (true)",
        "UPDATE licence_state SET last_state = 'active'",
        "DELETE FROM licence_state",
    ],
)
async def test_the_app_role_reaches_the_table_only_through_its_definers(
    world: World, statement: str
) -> None:
    async with world.app.state.db.platform_session() as session:
        with pytest.raises(Exception, match="permission denied"):
            await session.execute(text(statement))


async def test_each_definers_execute_list_is_the_app_role_only(world: World) -> None:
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


@pytest.mark.usefixtures("clean")
async def test_the_definer_hashes_the_document_itself(world: World) -> None:
    by, tenant = uuid.uuid4(), world.a.tenant
    async with world.app.state.db.platform_session() as session:
        assert await repository.read(session) is None
        await repository.put_document(
            session, DOCUMENT, STAMP, uploaded_by=by, uploaded_tenant=tenant
        )
    async with world.app.state.db.platform_session() as session:
        state = await repository.read(session)
    assert state is not None
    assert state.document == DOCUMENT
    assert state.document_sha256 == hashlib.sha256(DOCUMENT).hexdigest()  # never the caller's
    assert (state.stamp, state.uploaded_by, state.uploaded_tenant) == (STAMP, by, tenant)
    assert state.uploaded_at is not None
    assert (state.last_state, state.last_reasons) == (None, ())


@pytest.mark.usefixtures("clean")
async def test_a_document_and_a_decision_are_kept_apart_in_the_one_row(world: World) -> None:
    db = world.app.state.db
    async with db.platform_session() as session:
        await repository.put_decision(session, "read_only", ["key_mismatch", "keystore_missing"])
    async with db.platform_session() as session:
        await repository.put_document(session, DOCUMENT, STAMP)
    async with db.platform_session() as session:
        state = await repository.read(session)
    assert state is not None
    assert (state.last_state, state.last_reasons) == (
        "read_only",
        ("key_mismatch", "keystore_missing"),
    )
    assert state.document == DOCUMENT
    assert state.decided_at is not None
    rows = await world.sql("SELECT count(*) AS n FROM licence_state")
    assert rows[0]["n"] == 1


@pytest.mark.usefixtures("clean")
@pytest.mark.parametrize(
    ("document", "stamp", "message"),
    [
        (b"", STAMP, "empty or too large"),
        (b"x" * (repository.MAX_DOCUMENT_BYTES + 1), STAMP, "empty or too large"),
        (DOCUMENT, "not-a-stamp", "bad stamp"),
        (DOCUMENT, "2027-01-05|LIC|" + "B" * 64, "bad stamp"),
    ],
)
async def test_the_document_definer_refuses_what_it_does_not_allow(
    world: World, document: bytes, stamp: str, message: str
) -> None:
    async with world.app.state.db.platform_session() as session:
        with pytest.raises(Exception, match=message):
            await repository.put_document(session, document, stamp)


@pytest.mark.usefixtures("clean")
@pytest.mark.parametrize(
    ("state", "reasons", "message"),
    [
        ("locked", [], "bad state"),  # D-212: read-only, never a lock-out
        ("read_only", ["Key Mismatch"], "a reason is not a code"),
        ("read_only", ["x" * 41], "a reason is not a code"),
        ("grace", ["a"] * 17, "bad reasons"),
    ],
)
async def test_the_decision_definer_refuses_what_it_does_not_allow(
    world: World, state: str, reasons: list[str], message: str
) -> None:
    async with world.app.state.db.platform_session() as session:
        with pytest.raises(Exception, match=message):
            await repository.put_decision(session, state, reasons)


@pytest.mark.usefixtures("clean")
async def test_a_tenant_session_sees_the_same_single_state_and_no_tenant_owns_it(
    world: World,
) -> None:
    async with world.app.state.db.platform_session() as session:
        await repository.put_decision(session, "active", [])
    async with world.app.state.db.tenant_session(TenantContext(world.a.tenant)) as session:
        state = await repository.read(session)
    assert state is not None
    assert state.last_state == "active"
    columns = await world.sql(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'licence_state'"
    )
    assert "tenant_id" not in {c["column_name"] for c in columns}
