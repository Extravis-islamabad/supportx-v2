"""The installation record (WP-013 S2b-1; 0238): a definer-only platform table.

- The app role can't read or write `licence_installation` directly, only through its definers.
- The definers take no tenant input, and nothing of the record is visible to a tenant.
- One installation per database: another installation ID is refused, while a re-bind (a new key,
  the same ID) is accepted.
- Every field's shape is checked by the definer.
"""

import uuid
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import text

from app.core.tenancy import TenantContext
from app.modules.licensing.infra import installation as repository
from app.modules.licensing.infra.installation import InstallationRecord
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import World

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixtures, used by name

HASH = "h:" + "ab" * 32
EXECUTE_ACL = {
    "licence_installation_get": {"supportx_app"},
    "licence_installation_record": {"supportx_app"},
}


@pytest.fixture
async def clean(world: World) -> AsyncIterator[None]:
    """The record is one row per database: each test starts and ends without it (superuser)."""
    await world.sql("DELETE FROM licence_installation")
    yield
    await world.sql("DELETE FROM licence_installation")


def _record(**changes: Any) -> InstallationRecord:  # noqa: ANN401 - any field's test value
    base = InstallationRecord(
        installation_id=uuid.uuid4(),
        public_key=b"\x01" * 32,
        last_seen="lastseen.v1.1800000000.c2ln",
        mismatch_since=None,
        cluster_uid_hash=HASH,
    )
    return replace(base, **changes)


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT count(*) FROM licence_installation",
        (
            "INSERT INTO licence_installation (installation_id, public_key)"
            " VALUES (gen_random_uuid(), '\\x00')"
        ),
        "UPDATE licence_installation SET last_seen = NULL",
        "DELETE FROM licence_installation",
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
async def test_record_then_read_and_a_rebind_keeps_the_id(world: World) -> None:
    db = world.app.state.db
    first = _record()
    async with db.platform_session() as session:
        assert await repository.read(session) is None
        await repository.record(session, first)
    async with db.platform_session() as session:
        assert await repository.read(session) == first
    since = datetime(2027, 1, 2, tzinfo=UTC)
    rebound = _record(
        installation_id=first.installation_id, public_key=b"\x02" * 32, mismatch_since=since
    )
    async with db.platform_session() as session:
        await repository.record(session, rebound)
    async with db.platform_session() as session:
        assert await repository.read(session) == rebound


@pytest.mark.usefixtures("clean")
async def test_another_installation_is_refused(world: World) -> None:
    db = world.app.state.db
    async with db.platform_session() as session:
        await repository.record(session, _record())
    async with db.platform_session() as session:
        with pytest.raises(Exception, match="another installation is recorded"):
            await repository.record(session, _record())
    rows = await world.sql("SELECT count(*) AS n FROM licence_installation")
    assert rows[0]["n"] == 1


@pytest.mark.usefixtures("clean")
@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"public_key": b"\x01" * 31}, "bad installation or key"),
        ({"last_seen": "not-a-seal"}, "bad seal"),
        ({"last_seen": "lastseen.v1." + "x" * 300}, "bad seal"),
        ({"cluster_uid_hash": "6f0c1d2e-raw-uid"}, "bad cluster hash"),
        ({"cluster_uid_hash": "h:" + "AB" * 32}, "bad cluster hash"),
    ],
)
async def test_the_definer_checks_every_field(
    world: World, changes: dict[str, Any], message: str
) -> None:
    async with world.app.state.db.platform_session() as session:
        with pytest.raises(Exception, match=message):
            await repository.record(session, _record(**changes))


@pytest.mark.usefixtures("clean")
async def test_a_tenant_session_sees_the_same_single_record_and_no_tenant_owns_it(
    world: World,
) -> None:
    """No tenant input: a tenant's session reads the installation, never per-tenant rows."""
    record = _record()
    async with world.app.state.db.platform_session() as session:
        await repository.record(session, record)
    async with world.app.state.db.tenant_session(TenantContext(world.a.tenant)) as session:
        assert await repository.read(session) == record
    columns = await world.sql(
        "SELECT column_name FROM information_schema.columns"
        " WHERE table_name = 'licence_installation'"
    )
    assert "tenant_id" not in {c["column_name"] for c in columns}
