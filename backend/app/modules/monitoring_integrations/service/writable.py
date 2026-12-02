"""Whether this module may write for a tenant now (WP-053 S6/S7a; the licence's read-only rule).

MonetX in the tenant's plan **and** a licence that allows writes: active or grace. A suspended or
expired-past-grace (`read_only`) or `invalid` licence never does (architecture.md §13: read-only
means no new tickets or changes). `has_feature` alone is not enough, since features stay listed in
read-only. Used by the problems webhook and catch-up (S7a) and the topology import (S6).
"""

import uuid

from app.modules import licensing
from app.modules.licensing import EntitlementState
from app.modules.monitoring_integrations.service.connections import FEATURE

_WRITABLE = frozenset({EntitlementState.ACTIVE, EntitlementState.GRACE})


async def may_write(tenant: uuid.UUID) -> bool:
    """Whether this module may write for the tenant now (see the module docstring)."""
    if not await licensing.has_feature(tenant, FEATURE):
        return False
    return (await licensing.current_state(tenant)).state in _WRITABLE
