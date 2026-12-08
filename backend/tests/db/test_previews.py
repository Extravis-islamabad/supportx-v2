"""Preview the portal as a person (REQ-PRT-032, D-143; lane B's conditions). Real PostgreSQL.

Through the real session layer (the BFF fixture): the admin starts a preview from the console,
claims it from their own portal session with the one-time handoff, and every request carrying
the preview header then runs as the person, read-only, audited as the admin.
"""

import json
import uuid
from datetime import timedelta
from typing import TYPE_CHECKING

import asyncpg
import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.tenancy import (
    _SUPPORT_REQUEST,
    TenantContext,
    close_support_scope,
    open_support_scope,
)
from app.modules.identity_access.bff.cookies import DEV_COOKIE_NAME
from app.modules.identity_access.service import previews as previews_service
from app.modules.identity_access.tests.fake_idp import FakeUser
from tests.db.test_auth_bff import Bff, bff
from tooling import route_permissions

if TYPE_CHECKING:
    from app.core.database import Database

__all__ = ["bff"]  # the fixture, re-used

PREVIEWS = "/api/v1/identity/previews"
USERS = "/api/v1/users"  # users.view: the admin holds it, a requester does not


def _person(bff: Bff, roles: tuple[str, ...], tag: str) -> FakeUser:
    return bff.user("a", email=f"{tag}-{uuid.uuid4().hex[:8]}@demo.test", roles=roles)


async def _user_id(bff: Bff, user: FakeUser, *, app: str = "console") -> uuid.UUID:
    assert (await bff.login(user, app=app)).status_code in (302, 303)
    return uuid.UUID(str((await bff.me()).json()["user"]["id"]))


async def _write(bff: Bff, path: str, body: dict[str, object] | None = None) -> httpx.Response:
    return await bff.client.post(path, json=body or {}, headers={"X-CSRF-Token": await bff.csrf()})


async def _started(bff: Bff) -> tuple[FakeUser, uuid.UUID, dict[str, object]]:
    """A requester (signed in once, so they exist) and an admin's started preview of them."""
    person = _person(bff, ("requester",), "person")
    person_id = await _user_id(bff, person, app="portal")
    admin = _person(bff, ("tenant_admin", "technician"), "admin")
    await _user_id(bff, admin)
    started = await bff.client.post(
        PREVIEWS,
        json={"person_id": str(person_id)},
        headers={"X-CSRF-Token": await bff.csrf(), "Idempotency-Key": str(uuid.uuid4())},
    )
    assert started.status_code == 201, started.text
    assert started.headers["cache-control"] == "no-store"
    return admin, person_id, started.json()


async def _claimed(bff: Bff) -> tuple[FakeUser, uuid.UUID, str, str | None]:
    """...then claimed from the admin's own portal session (a new session: its own cookie)."""
    admin, person_id, started = await _started(bff)
    console_cookie = bff.cookie()
    assert (await bff.login(admin, app="portal")).status_code in (302, 303)
    claimed = await _write(bff, f"{PREVIEWS}/claim", {"handoff": started["handoff"]})
    assert claimed.status_code == 200, claimed.text
    return admin, person_id, str(started["id"]), console_cookie


async def _sql(bff: Bff, query: str, *args: object) -> list[asyncpg.Record]:
    conn = await asyncpg.connect(bff.db.admin_url)
    try:
        return await conn.fetch(query, *args)
    finally:
        await conn.close()


async def test_the_preview_runs_as_the_person_read_only_and_names_the_admin(bff: Bff) -> None:
    admin, person_id, preview_id, _ = await _claimed(bff)
    header = {"X-SupportX-Preview": preview_id}
    assert (await bff.client.get(USERS)).status_code == 200  # the admin, without the header
    as_person = await bff.client.get(USERS, headers=header)
    assert as_person.status_code == 403, as_person.text  # the requester's rights, not the admin's
    # Strictly read-only (D-143): any write is refused, whatever it is.
    refused = await bff.client.post(
        f"{PREVIEWS}/{preview_id}/end", headers={**header, "X-CSRF-Token": await bff.csrf()}
    )
    assert (refused.status_code, refused.json()["code"]) == (403, "preview_read_only")
    rows = await _sql(
        bff,
        "SELECT person_id, routes_seen, session_hash FROM user_previews WHERE id = $1",
        uuid.UUID(preview_id),
    )
    assert rows[0]["person_id"] == person_id
    seen = json.loads(rows[0]["routes_seen"])
    assert seen == ["/users"]  # route templates seen, never the refused write (condition 8)
    assert rows[0]["session_hash"] is not None
    # The audit names the admin, never the person (condition 6).
    started = await _sql(
        bff,
        "SELECT actor_id FROM audit_entries WHERE action = 'identity_access.preview_started'"
        " AND object_id = $1",
        preview_id,
    )
    assert started
    assert started[0]["actor_id"] != person_id
    del admin


async def test_the_handoff_is_single_use_and_the_header_is_bound_to_that_session(
    bff: Bff,
) -> None:
    admin, _, started = await _started(bff)
    console_cookie = bff.cookie()
    assert (await bff.login(admin, app="portal")).status_code in (302, 303)
    first = await _write(bff, f"{PREVIEWS}/claim", {"handoff": started["handoff"]})
    assert first.status_code == 200, first.text
    again = await _write(bff, f"{PREVIEWS}/claim", {"handoff": started["handoff"]})
    assert (again.status_code, again.json()["code"]) == (403, "preview_handoff_invalid")
    # The console session (another session of the same admin) cannot use the header.
    assert console_cookie is not None
    bff.client.cookies.set(DEV_COOKIE_NAME, console_cookie)
    other = await bff.client.get(USERS, headers={"X-SupportX-Preview": str(started["id"])})
    assert other.status_code in (401, 403), other.text


async def test_an_admin_without_the_preview_right_is_refused_even_when_may_preview_passes(
    bff: Bff,
) -> None:
    """Lane C's note 4 on #737: the right is checked by the route, not by may_preview."""
    person = _person(bff, ("requester",), "person")
    person_id = await _user_id(bff, person, app="portal")
    tech = _person(bff, ("technician",), "tech")  # sees more than a requester; no users.preview
    await _user_id(bff, tech)
    refused = await _write(bff, PREVIEWS, {"person_id": str(person_id)})
    assert refused.status_code == 403, refused.text


async def test_no_one_with_more_rights_than_the_admin_is_previewed(bff: Bff) -> None:
    other_admin = _person(bff, ("tenant_admin",), "other")
    other_id = await _user_id(bff, other_admin)
    admin = _person(bff, ("tenant_admin", "technician"), "admin")
    await _user_id(bff, admin)
    refused = await _write(bff, PREVIEWS, {"person_id": str(other_id)})
    assert (refused.status_code, refused.json()["code"]) == (403, "preview_not_allowed")


async def test_the_time_limit_ends_it_on_the_server(bff: Bff) -> None:
    _, _, preview_id, _ = await _claimed(bff)
    bff.clock.advance(timedelta(minutes=16))  # past the default 15
    late = await bff.client.get(USERS, headers={"X-SupportX-Preview": preview_id})
    assert late.status_code == 403, late.text
    rows = await _sql(
        bff, "SELECT end_reason FROM user_previews WHERE id = $1", uuid.UUID(preview_id)
    )
    assert rows[0]["end_reason"] == "expired"


async def test_end_and_sign_out_end_it(bff: Bff) -> None:
    _, _, preview_id, _ = await _claimed(bff)
    ended = await _write(bff, f"{PREVIEWS}/{preview_id}/end")
    assert (ended.status_code, ended.json()["end_reason"]) == (200, "ended")
    gone = await bff.client.get(USERS, headers={"X-SupportX-Preview": preview_id})
    assert (gone.status_code, gone.json()["code"]) == (403, "preview_ended")
    # A second preview, then the portal session signs out: it ends `signed_out`.
    _, _, second_id, _ = await _claimed(bff)
    out = await _write(bff, "/api/v1/auth/logout")
    assert out.status_code < 400, out.text
    rows = await _sql(
        bff, "SELECT end_reason FROM user_previews WHERE id = $1", uuid.UUID(second_id)
    )
    assert rows[0]["end_reason"] == "signed_out"


async def test_previews_stay_in_their_tenant(bff: Bff) -> None:
    _, _, preview_id, _ = await _claimed(bff)
    other_tenant = bff.tenants[1]
    conn = await asyncpg.connect(bff.db.app_url)
    try:
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.tenant_id', $1, true)", str(other_tenant))
            seen = await conn.fetch(
                "SELECT id FROM user_previews WHERE id = $1", uuid.UUID(preview_id)
            )
            assert seen == []
            changed = await conn.execute(
                "UPDATE user_previews SET end_reason = 'ended', ended_at = now() WHERE id = $1",
                uuid.UUID(preview_id),
            )
            assert changed == "UPDATE 0"
    finally:
        await conn.close()


# The admin's own read audits (condition 6) are the only writes a preview causes.
AUDIT_EVENT = "audit.entry.recorded"


async def _audit_events(bff: Bff) -> int:
    rows = await _sql(
        bff, "SELECT count(*) AS n FROM outbox_events WHERE event_type = $1", AUDIT_EVENT
    )
    return int(rows[0]["n"])


async def _count(bff: Bff, table: str) -> int:
    where = f" WHERE event_type <> '{AUDIT_EVENT}'" if table == "outbox_events" else ""
    rows = await _sql(bff, f"SELECT count(*) AS n FROM {table}{where}")  # noqa: S608 - constants
    return int(rows[0]["n"])


async def test_a_walk_through_every_get_writes_nothing_and_never_fails(bff: Bff) -> None:
    """Lane B's condition 6: every GET a preview can reach answers without a 5xx, and nothing
    is written for the person (no outbox events but the admin's own read audits, no
    notifications)."""
    _, person_id, preview_id, _ = await _claimed(bff)
    [row] = await _sql(
        bff,
        "SELECT admin_id, now() AS began FROM user_previews WHERE id = $1",
        uuid.UUID(preview_id),
    )
    admin_id, began = row["admin_id"], row["began"]
    header = {"X-SupportX-Preview": preview_id}
    gets = sorted(
        path
        for method, path, _, _ in route_permissions.api_routes(bff.app)
        # /auth/*: the session layer answers from the admin's own session (never the person's)
        # /ready: an infra probe with no tenant, never a preview (lane B)
        if method == "GET"
        and "{" not in path
        and not path.startswith("/api/v1/auth/")
        and path != "/api/v1/ready"
    )
    before = (await _count(bff, "outbox_events"), await _count(bff, "notifications"))
    audits_before = await _audit_events(bff)
    failed: dict[str, int] = {}
    for path in gets:
        answer = await bff.client.get(path, headers=header)
        if answer.status_code >= 500:
            failed[path] = answer.status_code
        elif previews_service.personal(path):
            assert answer.status_code == 403, (path, answer.text)  # condition 5
    assert failed == {}, sorted(failed)
    assert (await _count(bff, "outbox_events"), await _count(bff, "notifications")) == before
    # The only writes: the admin's own read audits (condition 6), each naming the person
    # previewed, never attributed to the person (lane B's #739 tightening).
    written = await _sql(
        bff,
        "SELECT actor_id, action, occurred_at, details->>'previewing_as' AS seen_as"
        " FROM audit_entries"
        " WHERE occurred_at >= $1 AND (actor_id = $2 OR actor_id = $3)",
        began,
        admin_id,
        person_id,
    )
    assert written, "the walk read something audited"
    odd = [
        (r["action"], r["occurred_at"].isoformat(), str(r["actor_id"]), r["seen_as"])
        for r in written
        if (r["actor_id"], r["seen_as"]) != (admin_id, str(person_id))
    ]
    assert odd == [], f"audited during the preview but not as the admin previewing: {odd}"
    assert await _audit_events(bff) - audits_before == len(written)


async def test_a_session_opened_without_a_user_cannot_write_in_a_preview(bff: Bff) -> None:
    """Lane B's #739 blocker: side work in a session opened for no one is read-only too."""
    _, person_id, preview_id, _ = await _claimed(bff)
    context = TenantContext(
        bff.tenants[0], person_id, previewed_by=uuid.uuid4(), preview_id=uuid.UUID(preview_id)
    )
    token = open_support_scope()
    try:
        _SUPPORT_REQUEST.set(context)
        database = bff.app.state.db
        with pytest.raises(DBAPIError, match="read-only transaction"):
            await _side_write(database, bff.tenants[0])
    finally:
        close_support_scope(token)


async def _side_write(database: "Database", tenant_id: uuid.UUID) -> None:
    async with database.tenant_session(TenantContext(tenant_id)) as session:
        await session.execute(text("UPDATE user_previews SET version = version WHERE true"))


async def test_auth_me_shows_the_person_to_the_preview_and_keeps_the_session_the_admins(
    bff: Bff,
) -> None:
    """Lane B's conditions 1-3: one resolver; the person's id, name, roles, permissions; the
    session's own fields (CSRF token) the admin's; never the person's e-mail."""
    _, person_id, preview_id, _ = await _claimed(bff)
    own = (await bff.me()).json()
    seen = await bff.client.get("/api/v1/auth/me", headers={"X-SupportX-Preview": preview_id})
    assert seen.status_code == 200, seen.text
    body = seen.json()
    assert body["user"]["id"] == str(person_id)
    assert body["user"]["roles"] == ["requester"]
    assert body["user"]["email"] == ""
    assert body["csrf_token"] == own["csrf_token"]  # the admin's session
    assert body["preview"]["id"] == preview_id
    assert body["preview"]["person"]["id"] == str(person_id)
    keys = {p["key"] for p in body["permissions"]}
    assert "users.view" not in keys  # the requester's, not the admin's
    assert own["preview"] is None  # without the header: the admin's own view, unchanged
    assert any(p["key"] == "users.view" for p in own["permissions"])
    foreign = await bff.client.get(
        "/api/v1/auth/me", headers={"X-SupportX-Preview": str(uuid.uuid4())}
    )
    assert (foreign.status_code, foreign.json()["code"]) == (403, "preview_ended")


async def test_the_other_auth_routes_ignore_the_header(bff: Bff) -> None:
    """Condition 3: logout with the header signs the admin's portal session out and ends it."""
    _, _, preview_id, _ = await _claimed(bff)
    out = await bff.client.post(
        "/api/v1/auth/logout",
        headers={"X-CSRF-Token": await bff.csrf(), "X-SupportX-Preview": preview_id},
    )
    assert out.status_code == 204, out.text
    rows = await _sql(
        bff, "SELECT end_reason FROM user_previews WHERE id = $1", uuid.UUID(preview_id)
    )
    assert rows[0]["end_reason"] == "signed_out"


async def test_the_claim_names_the_person_and_the_start_gives_the_portal_address(
    bff: Bff,
) -> None:
    admin, person_id, started = await _started(bff)
    assert str(started["open_url"]).endswith("/preview")
    assert "#" not in str(started["open_url"])
    assert (await bff.login(admin, app="portal")).status_code in (302, 303)
    claimed = await _write(bff, f"{PREVIEWS}/claim", {"handoff": started["handoff"]})
    body = claimed.json()
    assert body["person"]["id"] == str(person_id)
    assert set(body["person"]) == {"id", "display_name"}
    assert body["server_time"]


async def test_preview_refusals_never_raise_a_probing_alert(bff: Bff) -> None:
    """Lane B's #739 review: what a preview is refused (the person's own rights, its
    guardrail) is the preview working, never the admin probing: past the threshold, every
    refusal is still audited as the admin, and no probing entry or alert is raised."""
    _, _, preview_id, _ = await _claimed(bff)
    tenant = bff.tenants[0]
    await _sql(
        bff,
        "INSERT INTO audit_settings (tenant_id, retention_days, read_window_minutes,"
        " refusal_threshold, refusal_window_minutes, read_categories)"
        " VALUES ($1, 365, 60, 3, 60, '[]'::jsonb)"
        " ON CONFLICT (tenant_id) DO UPDATE SET refusal_threshold = 3",
        tenant,
    )
    [row] = await _sql(
        bff,
        "SELECT admin_id, now() AS began FROM user_previews WHERE id = $1",
        uuid.UUID(preview_id),
    )
    header = {"X-SupportX-Preview": preview_id}
    for path in sorted(
        path
        for method, path, _, _ in route_permissions.api_routes(bff.app)
        if method == "GET"
        and "{" not in path
        and not path.startswith("/api/v1/auth/")
        and path != "/api/v1/ready"
    ):
        await bff.client.get(path, headers=header)
    refused = await _sql(
        bff,
        "SELECT count(*) AS n FROM audit_entries WHERE occurred_at >= $1 AND actor_id = $2"
        " AND outcome = 'refused'",
        row["began"],
        row["admin_id"],
    )
    assert refused[0]["n"] >= 3, "the walk was refused past the threshold"
    probing = await _sql(
        bff,
        "SELECT count(*) AS n FROM audit_entries WHERE occurred_at >= $1"
        " AND action = 'audit.probing_detected'",
        row["began"],
    )
    alerts = await _sql(
        bff,
        "SELECT count(*) AS n FROM outbox_events WHERE created_at >= $1"
        " AND event_type = 'audit.alert.raised'",
        row["began"],
    )
    assert (probing[0]["n"], alerts[0]["n"]) == (0, 0)


@pytest.mark.parametrize("gone", ["deactivated", "sign_in_blocked"])
async def test_a_preview_of_someone_who_may_no_longer_act_shows_nothing_of_their_old_rights(
    bff: Bff, gone: str
) -> None:
    """D-209 and #798 since this was approved (the coordinator's condition): a preview of a person
    who is deactivated, or blocked from signing in, shows what they could see now, which is
    nothing: refused, or a view with no permissions, never their old grants."""
    _, person_id, preview_id, _ = await _claimed(bff)
    header = {"X-SupportX-Preview": preview_id}
    before = await bff.client.get("/api/v1/auth/me", headers=header)
    assert before.status_code == 200, before.text
    assert before.json()["permissions"], before.text  # the requester's own rights, while active
    if gone == "deactivated":
        await _sql(bff, "UPDATE users SET status = 'disabled' WHERE id = $1", person_id)
    else:
        await _sql(
            bff,
            "UPDATE users SET sign_in_blocked_at = now(),"
            " sign_in_block_reason_text = 'Account under investigation' WHERE id = $1",
            person_id,
        )
    # As the change itself would (an access change bumps the tenant's subject generation).
    tenant = (await _sql(bff, "SELECT tenant_id FROM users WHERE id = $1", person_id))[0]
    await bff.app.state.policy.invalidate(tenant["tenant_id"])
    after = await bff.client.get("/api/v1/auth/me", headers=header)
    if after.status_code == 200:
        assert after.json()["permissions"] == [], after.text
    else:
        assert after.status_code in (401, 403), after.text
    walked = await bff.client.get(USERS, headers=header)
    assert walked.status_code in (401, 403), walked.text
