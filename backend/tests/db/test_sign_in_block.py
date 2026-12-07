"""D-209 "Disable in SupportX now" (REQ-SEC-012 AC2), through the real resolver and sign-in.

A block holds from its commit, whatever the directory says: sign-in is refused, the person's API
keys are revoked and stop working, they hold nothing, and only "allow sign-in again" lifts it.
Their Keycloak sessions end in the background, retried until done, the first failure audited once.
"""

import uuid
from dataclasses import dataclass
from typing import Any

import asyncpg
import httpx
import pytest

from app.core.tenancy import TenantContext
from app.modules.identity_access import subject_for
from app.modules.identity_access.infra.keycloak_admin import IdentityAdminUnavailable
from app.modules.identity_access.service import sign_in_block_sessions
from app.modules.identity_access.service.policy import ValkeySubjectCache
from tests.db.test_api_keys import ADMIN, _as_key, _make, _signed_in
from tests.db.test_auth_bff import Bff, bff  # noqa: F401 - the fixture, reused

pytestmark = pytest.mark.db

VICTIM = "blocked@demo.test"


async def _row(world: Bff, email: str) -> asyncpg.Record:
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        # This test's tenant "a": the database is shared by the module's tests, each its own.
        row = await conn.fetchrow(
            "SELECT id, tenant_id, version, external_subject FROM users"
            " WHERE email = $1 AND tenant_id = $2",
            email,
            world.tenants[0],
        )
    finally:
        await conn.close()
    assert row is not None
    return row


async def _post(world: Bff, csrf: str, path: str, version: int, **json: Any) -> httpx.Response:  # noqa: ANN401 - JSON
    return await world.client.post(
        f"/api/v1/users/{path}",
        json=json or None,
        headers={"X-CSRF-Token": csrf, "If-Match": f'"{version}"'},
    )


async def test_disable_now_refuses_sign_in_keys_and_access_until_allowed_again(
    bff: Bff,  # noqa: F811
) -> None:
    # The person to block signs in and makes an API key.
    victim_csrf = await _signed_in(bff, *ADMIN, email=VICTIM)
    key = (await _make(bff, victim_csrf)).json()["key"]
    victim = await _row(bff, VICTIM)
    async with _as_key(bff, key) as api:
        assert (await api.get("/api/v1/users")).status_code == 200
    async with bff.app.state.db.tenant_session(TenantContext(victim["tenant_id"])) as session:
        assert (await subject_for(session, victim["tenant_id"], victim["id"])).grants

    # An administrator blocks them; not themselves.
    csrf = await _signed_in(bff, *ADMIN)
    admin = await _row(bff, "admin@demo.test")
    own = await _post(bff, csrf, f"{admin['id']}/block-sign-in", admin["version"], reason="x")
    assert (own.status_code, own.json()["code"]) == (403, "cannot_block_own_sign_in")
    blocked = await _post(
        bff, csrf, f"{victim['id']}/block-sign-in", victim["version"], reason="Laptop stolen"
    )
    assert blocked.status_code == 200, blocked.text
    body = blocked.json()
    assert body["sign_in_blocked_at"] is not None
    assert body["sign_in_block_reason_text"] == "Laptop stolen"
    assert body["sign_in_block_sessions_pending"] is True  # they have a Keycloak account
    assert body["status"] == "active"  # a block is not a deactivation: the seat stays

    # From the commit: the key is revoked and refused, they hold nothing, sign-in is refused.
    async with _as_key(bff, key) as api:
        assert (await api.get("/api/v1/users")).status_code == 401
    async with bff.app.state.db.tenant_session(TenantContext(victim["tenant_id"])) as session:
        assert not (await subject_for(session, victim["tenant_id"], victim["id"])).grants
    refused = await bff.login(bff.user("a", email=VICTIM, roles=ADMIN))
    assert (refused.status_code, refused.json()["code"]) == (403, "sign_in_blocked")

    # Deactivating and reactivating changes nothing about it: only "allow" lifts the block.
    csrf = await _signed_in(bff, *ADMIN)
    current = await _row(bff, VICTIM)
    allowed = await _post(bff, csrf, f"{victim['id']}/allow-sign-in", current["version"])
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["sign_in_blocked_at"] is None
    back = await bff.login(bff.user("a", email=VICTIM, roles=ADMIN))
    assert back.status_code == 302, back.text
    async with _as_key(bff, key) as api:  # the revoked key never comes back
        assert (await api.get("/api/v1/users")).status_code == 401


class MemoryValkey:
    """Just what the subject cache uses (mget, set, incr), in memory: a cache that keeps."""

    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    async def mget(self, *keys: str) -> list[str | None]:
        return [self.data.get(key) for key in keys]

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        del ex
        self.data[key] = value

    async def incr(self, key: str) -> int:
        self.data[key] = str(int(self.data.get(key, "0")) + 1)
        return int(self.data[key])


async def test_a_cached_subject_stops_at_the_commit_with_no_consumer_running(
    bff: Bff,  # noqa: F811
) -> None:
    """Lane C's #801 review: the block makes the tenant's compiled subjects stale in the API
    process at its commit (as a role change does), never only when the event's consumer runs:
    a warm cache would let the blocked person's mobile session or realtime token act meanwhile."""
    await _signed_in(bff, *ADMIN, email=VICTIM)
    victim = await _row(bff, VICTIM)
    policy = bff.app.state.policy
    policy.cache = ValkeySubjectCache(MemoryValkey(), prefix="t:", ttl_seconds=600)
    tenant = victim["tenant_id"]
    async with bff.app.state.db.tenant_session(TenantContext(tenant)) as session:
        assert (await policy.subject(tenant, victim["id"], session)).grants  # compiled, cached
    async with bff.app.state.db.tenant_session(TenantContext(tenant)) as session:
        assert (await policy.subject(tenant, victim["id"], session)).grants  # from the cache

    csrf = await _signed_in(bff, *ADMIN)
    blocked = await _post(
        bff, csrf, f"{victim['id']}/block-sign-in", victim["version"], reason="Phone lost"
    )
    assert blocked.status_code == 200, blocked.text
    # No consumer runs in this test: only the commit's own invalidation can make this empty.
    async with bff.app.state.db.tenant_session(TenantContext(tenant)) as session:
        after = await policy.subject(tenant, victim["id"], session)
    assert not after.grants


@dataclass
class FlakyKeycloak:
    """Keycloak's admin API: unreachable for `failures` calls, then answering."""

    failures: int
    signed_out: list[str]

    async def logout_user(self, user_id: str) -> None:
        if self.failures:
            self.failures -= 1
            raise IdentityAdminUnavailable
        self.signed_out.append(user_id)

    async def revoke_offline_sessions(self, user_id: str) -> int:
        del user_id
        return 0

    async def close(self) -> None:
        return None


async def _audits(world: Bff, action: str, user_id: uuid.UUID) -> int:
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        return int(
            await conn.fetchval(
                "SELECT count(*) FROM audit_entries WHERE action = $1 AND object_id = $2",
                action,
                str(user_id),
            )
        )
    finally:
        await conn.close()


async def test_keycloak_sign_outs_are_retried_until_done_and_the_failure_audited_once(
    bff: Bff,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _signed_in(bff, *ADMIN, email=VICTIM)
    victim = await _row(bff, VICTIM)
    csrf = await _signed_in(bff, *ADMIN)
    blocked = await _post(
        bff, csrf, f"{victim['id']}/block-sign-in", victim["version"], reason="Investigation"
    )
    assert blocked.status_code == 200, blocked.text

    keycloak = FlakyKeycloak(failures=2, signed_out=[])
    monkeypatch.setattr(sign_in_block_sessions, "admin_factory", lambda _settings: keycloak)

    async def sweep() -> int:
        return await sign_in_block_sessions.end_pending(
            bff.app.state.db, victim["tenant_id"], bff.settings
        )

    assert await sweep() == 0  # Keycloak down: still pending, the failure audited
    assert await sweep() == 0  # still down: retried, not audited again
    failed = "user.sign_in_block_sessions_failed"
    assert await _audits(bff, failed, victim["id"]) == 1
    pending = (await bff.client.get(f"/api/v1/users/{victim['id']}")).json()
    assert pending["sign_in_block_sessions_pending"] is True  # "still being ended"

    assert await sweep() == 1  # Keycloak back: signed out, done
    assert keycloak.signed_out == [victim["external_subject"]]
    assert await _audits(bff, "user.sign_in_block_sessions_ended", victim["id"]) == 1
    done = (await bff.client.get(f"/api/v1/users/{victim['id']}")).json()
    assert done["sign_in_block_sessions_pending"] is False
    assert await sweep() == 0  # nothing left to do
