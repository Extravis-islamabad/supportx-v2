"""`service_account_ids`: service accounts, active or not (lane A's #647 touch rule).

A user actor that isn't a service account is a person, even one deactivated since; a vendor's
support engineer (D-173) is a person. Another tenant's IDs are never answered (RLS).
"""

import uuid

import pytest

from app.core.tenancy import TenantContext
from app.modules.identity_access import service_account_ids
from tests.db.shared_world import MODULE_LOOP, module_world, shared_world
from tests.db.test_incidents_api import World
from tests.db.test_users_api import seed_users

pytestmark = [pytest.mark.db, MODULE_LOOP]

__all__ = ["module_world", "shared_world"]  # the fixtures, used by name


async def test_only_service_accounts_active_or_not_and_only_this_tenants(world: World) -> None:
    a, b = world.a, world.b
    service, retired_service, removed_service, person, gone_person, vendor = await seed_users(
        world.db,
        a.tenant,
        [
            {"user_type": "technician"},  # made a service account below
            {"user_type": "technician", "status": "disabled"},  # likewise
            {"user_type": "technician"},  # likewise, then soft-deleted
            {"user_type": "technician"},
            {"user_type": "technician", "status": "disabled"},
            {"user_type": "vendor_support"},
        ],
    )
    [elsewhere] = await seed_users(world.db, b.tenant, [{"user_type": "technician"}])
    made = [service, retired_service, removed_service]
    for tenant, ids in ((a.tenant, made), (b.tenant, [elsewhere])):
        # A service account never signs in (0052's check): no subject, no address.
        await world.sql(
            "UPDATE users SET user_type = 'service', external_subject = NULL, email = NULL,"
            " can_sign_in = false WHERE tenant_id = $1 AND id = ANY($2::uuid[])",
            tenant,
            ids,
        )
    await world.sql(
        "UPDATE users SET deleted_at = now() WHERE tenant_id = $1 AND id = $2",
        a.tenant,
        removed_service,
    )  # lane C's #651 note: a removed account is still not a person
    asked = [
        service,
        retired_service,
        removed_service,
        person,
        gone_person,
        vendor,
        elsewhere,
        uuid.uuid4(),
    ]
    async with world.app.state.db.tenant_session(TenantContext(a.tenant)) as session:
        found = await service_account_ids(session, asked)
        assert await service_account_ids(session, []) == frozenset()
    assert found == {service, retired_service, removed_service}
