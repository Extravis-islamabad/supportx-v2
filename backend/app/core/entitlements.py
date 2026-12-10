"""Route guard seam for entitlements (architecture.md §13.1, §13.6; WP-009; CLAUDE.md rule f).

Core cannot import modules, so it only defines the hook. The module registry wraps every module's
routers with `route_guard(spec.feature)`; the licensing module registers the real
`EntitlementGate` on app.state at startup. For each request the guard then:

1. skips routes marked `@entitlement_exempt` (health probes, the login flow: no tenant yet);
2. resolves the tenant (memoised per request, see app/core/tenancy.py);
3. asks the gate, which raises 403 `entitlement_required` when the module's feature is not in the
   tenant's plan, and 403 `read_only_mode` for a write (any method but GET/HEAD/OPTIONS) while the
   tenant is read-only, unless the route is marked `@read_only_exempt` (exports, logout);
4. copies the headers the gate returns (the grace-period warning) onto the response.

Without a gate (no licensing module, or no database in a dev/test run) requests pass: the
production profile always has a database, so the gate is always installed there.
"""

from collections.abc import Awaitable, Callable, Mapping
from typing import Any, Protocol, TypeVar

from fastapi import Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import REQUEST_SESSION_STATE
from app.core.tenancy import TenantContext, resolve_tenant

ENTITLEMENT_GATE_STATE = "entitlement_gate"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

_EXEMPT_ATTR = "__supportx_entitlement_exempt__"
_READ_ONLY_EXEMPT_ATTR = "__supportx_read_only_exempt__"
# On each guard: (feature or None, MODULE_LEVEL or ROUTE_LEVEL), read by the route-permission map.
FEATURE_ATTR = "__supportx_feature__"
MODULE_LEVEL = "module"
ROUTE_LEVEL = "route"


class EntitlementGate(Protocol):
    """What the guard asks per request; implemented by the licensing module."""

    async def check_request(
        self,
        context: TenantContext,
        *,
        feature: str | None,
        write: bool,
        session: AsyncSession | None = None,
    ) -> Mapping[str, str]:
        """Raise the problem that blocks this request, or return headers to add to the response."""
        ...


Endpoint = TypeVar("Endpoint", bound=Callable[..., Any])


def entitlement_exempt(endpoint: Endpoint) -> Endpoint:
    """Mark a route as outside entitlement checks (no tenant needed: health, login flow)."""
    setattr(endpoint, _EXEMPT_ATTR, True)
    return endpoint


def read_only_exempt(endpoint: Endpoint) -> Endpoint:
    """Mark a non-GET route that must keep working in read-only mode (exports, logout)."""
    setattr(endpoint, _READ_ONLY_EXEMPT_ATTR, True)
    return endpoint


def _guard(feature: str | None, *, level: str) -> Callable[[Request, Response], Awaitable[None]]:
    """The one entitlement check, for a router's feature or a single route's (lane B, rule 8).

    Both levels share this body, so an exempt endpoint, the read-only write rule and the headers
    behave the same whichever level names the feature: only where the feature comes from differs.
    """

    async def guard(request: Request, response: Response) -> None:
        endpoint = request.scope.get("endpoint")
        if getattr(endpoint, _EXEMPT_ATTR, False):
            return
        gate: EntitlementGate | None = getattr(request.app.state, ENTITLEMENT_GATE_STATE, None)
        if gate is None:
            return
        context = await resolve_tenant(request)
        write = request.method not in SAFE_METHODS and not getattr(
            endpoint, _READ_ONLY_EXEMPT_ATTR, False
        )
        # The request's own connection if it already holds one (see REQUEST_SESSION_STATE).
        session = getattr(request.state, REQUEST_SESSION_STATE, None)
        headers = await gate.check_request(context, feature=feature, write=write, session=session)
        response.headers.update(headers)

    # `make route-permissions` reads it for the Feature column: which feature, at which level.
    setattr(guard, FEATURE_ATTR, (feature, level))
    return guard


def route_guard(feature: str | None) -> Callable[[Request, Response], Awaitable[None]]:
    """Dependency the module registry adds to every route of a module needing `feature`."""
    return _guard(feature, level=MODULE_LEVEL)


def requires_feature(feature: str) -> Any:  # noqa: ANN401 - FastAPI's Depends(...) marker
    """One route narrower than its router: `dependencies=[requires_feature(Feature.X)]`.

    The router's own check (`_guard`), so a tenant without `feature` is refused with 403
    `entitlement_required` before the endpoint runs. The service keeps its own check (callers
    outside HTTP, and defence in depth).
    """
    return Depends(_guard(str(feature), level=ROUTE_LEVEL))
