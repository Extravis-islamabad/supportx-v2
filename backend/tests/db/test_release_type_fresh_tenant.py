"""A brand-new tenant can give its first release a type (the coordinator, 2026-12-11, POC).

#894's e2e run saw `release_type` refused (422) on a release's create, for "standard" and
"minor" alike, and asked whether a fresh tenant's release types are seeded before they are
checked. They are: the create simply takes no type (its body forbids unknown fields, so any
`release_type` there is an unknown field), and the type is set on the release's details, whose
check reads the type's settings first, which seeds them. Pinned here on a tenant nobody has
read anything of yet.
"""

from types import SimpleNamespace
from typing import cast

import asyncpg

from conftest import assign_system_role, create_tenant
from tests.db.test_incidents_api import Org, World, world
from tests.db.test_releases_api import REL, details, new_release
from tests.db.test_users_api import seed_users

__all__ = ["world"]


async def _type_rows(world: World, tenant: object) -> int:
    conn = await asyncpg.connect(world.db.admin_url)
    try:
        # The admin role bypasses RLS: the tenant is named explicitly.
        count = await conn.fetchval(
            "SELECT count(*) FROM work_item_reasons"
            " WHERE tenant_id = $1 AND type = 'release' AND list = 'release_type'",
            tenant,
        )
    finally:
        await conn.close()
    return int(count)


async def test_a_fresh_tenant_s_first_release_gets_its_type(world: World) -> None:
    tenant = await create_tenant(world.db.migrator_url, "Fresh POC install")
    (admin,) = await seed_users(world.db, tenant, [{"user_type": "technician"}])
    await assign_system_role(world.db.admin_url, tenant, admin, "tenant_admin")
    org = cast("Org", SimpleNamespace(tenant=tenant, requester=admin, admin=admin))
    # Fresh: nothing of the release settings exists yet (else this proves nothing).
    assert await _type_rows(world, tenant) == 0

    # The create takes no type: one sent there is an unknown field, whatever its code (#894).
    refused = await new_release(world, org, admin, release_type="minor")
    assert refused.status_code == 422, refused.text
    assert [e["field"] for e in refused.json()["errors"]] == ["body.release_type"]

    # Made without one, the release takes "minor" on its details at once: the check seeds the
    # type's settings before it reads them.
    made = await new_release(world, org, admin)
    assert made.status_code == 201, made.text
    typed = await details(world, org, made.json(), release_type="minor")
    assert typed.status_code == 200, typed.text
    assert typed.json()["release_type"] == "minor"
    assert await _type_rows(world, tenant) > 0
    shown = await world.call("GET", f"{REL}/{made.json()['id']}/details", org, admin)
    assert shown.status_code == 200, shown.text
    assert shown.json()["release_type"] == "minor"
