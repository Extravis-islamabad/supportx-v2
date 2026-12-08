"""The IT desk is made on first need even when its usual code is taken (polish bundle, QA 12-08).

A tenant whose live desks already hold the code "it" (made by hand before the default existed)
got a 500: the default desk's insert did nothing on the code clash and the re-read found no
default. The IT desk now takes the first free code. Two first reads at once still make one desk:
the second insert waits on the unique index, does nothing, and its re-read sees the first.
"""

import uuid

import pytest

from app.core.tenancy import TenantContext
from app.modules.organization.service import structure
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import World

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixtures, re-used


async def _tenant_with_desks(world: World, *codes: str) -> uuid.UUID:
    """A fresh tenant with no default desk, only ordinary desks holding `codes`."""
    tenant = uuid.uuid4()
    await world.sql(
        "INSERT INTO tenants (id, name, slug) VALUES ($1, 'Desk codes', $2)",
        tenant,
        f"t-{tenant.hex[:12]}",
    )
    for code in codes:
        await world.sql(
            "INSERT INTO desks (id, tenant_id, code, labels) VALUES"
            " (gen_random_uuid(), $1, $2, '{}'::jsonb)",
            tenant,
            code,
        )
    return tenant


async def test_the_it_desk_takes_the_first_free_code_when_it_is_taken(world: World) -> None:
    tenant = await _tenant_with_desks(world, "it", "it_2")
    async with world.app.state.db.tenant_session(TenantContext(tenant)) as session:
        made = await structure.default_desk(session)
    assert made.is_default is True
    assert made.code == "it_3"
    async with world.app.state.db.tenant_session(TenantContext(tenant)) as session:
        again = await structure.default_desk(session)
    assert again.id == made.id  # made once, found after
    rows = await world.sql(
        "SELECT code, is_default FROM desks WHERE tenant_id = $1 ORDER BY code", tenant
    )
    assert [(r["code"], r["is_default"]) for r in rows] == [
        ("it", False),
        ("it_2", False),
        ("it_3", True),
    ]


async def test_a_tenant_with_no_desks_still_gets_the_code_it(world: World) -> None:
    tenant = await _tenant_with_desks(world)
    async with world.app.state.db.tenant_session(TenantContext(tenant)) as session:
        made = await structure.default_desk(session)
    assert (made.code, made.is_default) == ("it", True)
