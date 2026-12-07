"""A deactivated named approver decides nothing (lane B's finding, confirmed by lane A, 2026-12-07).

An e-mailed action link and a reply mail compile the approver's subject with no session
(`identity_access.subject_for`). For a person who is not active that is the subject that may do
nothing, but it keeps their user_id; a staged or workflow approval used to let its named approver
decide by the id alone. Now the named approver must also be active, and deactivating a person
revokes their open action links as well.

Each case flips a pending service request approval to the kind under test (a workflow's, or a
record stage's, as a change's CAB level) and the approver's status by SQL, so the link and the
reply-mail channels are exercised end to end through the same engine as in production.
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

import pytest

from app.core.errors import Conflict, PermissionDenied
from app.core.tenancy import TenantContext
from app.modules.identity_access import subject_for
from app.modules.identity_access.service import people
from app.modules.work_items.infra.models import WorkItemApproval
from app.modules.work_items.service import approval_mail, approvals
from app.shared import action_links
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import World
from tests.db.test_request_channels_api import _db, _reply, _waiting_request

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixtures, re-used

# The kinds of approval whose named approver decides by being named (approvals._may_decide).
WORKFLOW = (
    "UPDATE work_item_approvals SET purpose = 'workflow', workflow_instance_id = gen_random_uuid(),"
    " workflow_command = 'ask' WHERE id = $1"
)
STAGED = "UPDATE work_item_approvals SET record_stage = 'cab' WHERE id = $1"


@asynccontextmanager
async def _disabled(world: World, user_id: uuid.UUID) -> AsyncIterator[None]:
    """The person is not active for the block (the shared world gets them back afterwards)."""
    await world.sql("UPDATE users SET status = 'disabled' WHERE id = $1", user_id)
    try:
        yield
    finally:
        await world.sql("UPDATE users SET status = 'active' WHERE id = $1", user_id)


async def _state(world: World, row_id: uuid.UUID) -> str:
    (row,) = await world.sql("SELECT state FROM work_item_approvals WHERE id = $1", row_id)
    return str(row["state"])


async def _link(world: World, row_id: uuid.UUID) -> str:
    """An approval link for the row's named approver, issued as the notification would."""
    database = _db(world)
    try:
        async with database.tenant_session(TenantContext(world.a.tenant)) as session:
            row = await session.get(WorkItemApproval, row_id)
            assert row is not None
            tokens = await approvals.issue_links(session, [row])
            return tokens[row_id]
    finally:
        await database.dispose()


async def _use(world: World, token: str, approver: uuid.UUID) -> None:
    """The no-sign-in link's use, as `system/api/action_links.py` does it."""
    database = _db(world)
    try:
        async with database.tenant_session(
            TenantContext(world.a.tenant, user_id=approver)
        ) as session:
            subject = await subject_for(session, world.a.tenant, approver)
            await action_links.use(session, token, subject, {"decision": "approve"})
    finally:
        await database.dispose()


async def test_an_inactive_person_s_subject_keeps_their_id_but_is_not_active(world: World) -> None:
    a = world.a
    database = _db(world)
    try:
        async with (
            _disabled(world, a.tech_b),
            database.tenant_session(TenantContext(a.tenant)) as session,
        ):
            gone = await subject_for(session, a.tenant, a.tech_b)
        async with database.tenant_session(TenantContext(a.tenant)) as session:
            back = await subject_for(session, a.tenant, a.tech_b)
    finally:
        await database.dispose()
    assert gone.user_id == a.tech_b  # why the id alone was never enough
    assert gone.active is False
    assert back.active is True
    # The cached form keeps it (a missing key, from a subject cached before this: active).
    assert type(gone).from_dict(gone.to_dict()).active is False


@pytest.mark.parametrize("kind", [WORKFLOW, STAGED], ids=["workflow", "staged"])
async def test_a_deactivated_named_approver_cannot_decide_by_link(world: World, kind: str) -> None:
    _, row_id, approver = await _waiting_request(world, world.a)
    await world.sql(kind, row_id)
    token = await _link(world, row_id)
    async with _disabled(world, approver):
        with pytest.raises((PermissionDenied, Conflict)):
            await _use(world, token, approver)
    assert await _state(world, row_id) == "pending"


@pytest.mark.parametrize("kind", [WORKFLOW, STAGED], ids=["workflow", "staged"])
async def test_a_deactivated_named_approver_cannot_decide_by_reply_mail(
    world: World, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    record_id, row_id, approver = await _waiting_request(world, world.a)
    await world.sql(kind, row_id)
    async with _disabled(world, approver):
        outcome = await _reply(
            world, monkeypatch, record_id, approver, sender=approver, text="Approved"
        )
    assert outcome == (approval_mail.NOT_ALLOWED, True)
    assert await _state(world, row_id) == "pending"


@pytest.mark.parametrize("kind", [WORKFLOW, STAGED], ids=["workflow", "staged"])
async def test_an_active_named_approver_still_decides_by_link_and_by_reply(
    world: World, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    _, by_link, approver = await _waiting_request(world, world.a)
    await world.sql(kind, by_link)
    await _use(world, await _link(world, by_link), approver)
    assert await _state(world, by_link) == "approved"
    record_id, by_mail, approver = await _waiting_request(world, world.a)
    await world.sql(kind, by_mail)
    outcome = await _reply(
        world, monkeypatch, record_id, approver, sender=approver, text="Approved"
    )
    assert outcome == (None, True)
    assert await _state(world, by_mail) == "approved"


async def test_a_plain_request_approval_still_refuses_a_deactivated_approver(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    record_id, row_id, approver = await _waiting_request(world, world.a)
    token = await _link(world, row_id)
    async with _disabled(world, approver):
        with pytest.raises((PermissionDenied, Conflict)):
            await _use(world, token, approver)
        outcome = await _reply(
            world, monkeypatch, record_id, approver, sender=approver, text="Approved"
        )
    assert outcome == (approval_mail.NOT_ALLOWED, True)
    assert await _state(world, row_id) == "pending"


@pytest.mark.parametrize("directory", [None, "ldap"], ids=["admin", "directory"])
async def test_deactivating_a_person_revokes_their_open_action_links(
    world: World, directory: Literal["ldap"] | None
) -> None:
    a = world.a
    _, row_id, approver = await _waiting_request(world, a)
    await _link(world, row_id)
    (user,) = await world.sql("SELECT version FROM users WHERE id = $1", approver)
    database = _db(world)
    try:
        async with database.tenant_session(TenantContext(a.tenant, user_id=a.admin)) as session:
            await people.deactivate(
                session,
                a.admin,
                approver,
                expected_version=int(user["version"]),
                directory=directory,  # the admin's, or the directory sync's leaver path
            )
    finally:
        await database.dispose()
    try:
        open_links = await world.sql(
            "SELECT count(*) AS n FROM action_links WHERE tenant_id = $1 AND recipient_id = $2"
            " AND revoked_at IS NULL AND used_at IS NULL",
            a.tenant,
            approver,
        )
        assert open_links[0]["n"] == 0
    finally:
        await world.sql("UPDATE users SET status = 'active' WHERE id = $1", approver)
