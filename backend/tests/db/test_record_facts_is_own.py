"""The records port's `is_own` (WP-060 S3; lane A's notes, 2026-12-02).

Ownership only, the portal's own rule: the requester or the on-behalf-of person. Never a staff
right (a lead with incidents.view at `all` who is not the requester gets False), never trash,
never another tenant, never an exception on an unknown id. The incident world of
test_incidents_api.py.
"""

import uuid
from dataclasses import dataclass

import pytest

from app.core.tenancy import TenantContext
from app.modules.identity_access import subject_for
from app.shared.records.ports import record_facts
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import World

__all__ = ["module_world", "shared_world"]  # fixtures, re-used
pytestmark = [pytest.mark.db, MODULE_LOOP]


@dataclass(frozen=True)
class _Actor:
    tenant_id: uuid.UUID
    user_id: uuid.UUID


async def test_is_own_is_the_requester_or_the_on_behalf_of_person_only(world: World) -> None:
    a, b = world.a, world.b
    mine = uuid.UUID((await world.create(a, a.admin, group_id=str(a.ga)))["id"])
    for_them = uuid.UUID((await world.create(a, a.admin, group_id=str(a.ga)))["id"])
    await world.sql(
        "UPDATE work_items SET on_behalf_of_id = $2 WHERE id = $1", for_them, a.requester2
    )
    trashed = uuid.UUID((await world.create(a, a.admin, group_id=str(a.ga)))["id"])
    await world.sql("UPDATE work_items SET deleted_at = now() WHERE id = $1", trashed)
    facts = record_facts("incident")
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        requester = await subject_for(session, a.tenant, a.requester)
        requester2 = await subject_for(session, a.tenant, a.requester2)
        lead = await subject_for(session, a.tenant, a.lead)  # incidents.* at `all`
        assert await facts.is_own(session, requester, mine) is True
        assert await facts.is_own(session, requester, for_them) is True  # still its requester
        assert await facts.is_own(session, requester2, for_them) is True  # on behalf of them
        assert await facts.is_own(session, requester2, mine) is False  # another requester
        assert await facts.is_own(session, requester, trashed) is False  # trash never
        assert await facts.is_own(session, requester, uuid.uuid4()) is False  # unknown: no raise
        # A staff right never makes a record one's own (is_own is not a staff check).
        assert await facts.visible(session, lead, [mine]) == {mine}
        assert await facts.is_own(session, lead, mine) is False
        # The tenant is named on top of RLS: the same person id under another tenant is False.
        assert await facts.is_own(session, _Actor(b.tenant, a.requester), mine) is False
        # Another type never answers for an incident.
        assert await record_facts("problem").is_own(session, requester, mine) is False
    async with world.app.state.db.tenant_session(TenantContext(b.tenant)) as session:
        other = await subject_for(session, b.tenant, b.requester)
        assert await facts.is_own(session, other, mine) is False  # tenant B: RLS
