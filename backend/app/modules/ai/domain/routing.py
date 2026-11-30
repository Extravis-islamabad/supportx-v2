"""Which provider and model serve an AI feature for a tenant (REQ-AI-011, 012, 016). Pure.

A tenant has providers (the built-in local one, always there, and cloud ones an admin adds) and
routes: one default route and an override per feature. A call follows the feature's route, else
the default route, else the built-in local model (WP-059a condition 1: a cloud route exists only
after an admin saves one). Each route may name a fallback, used after one retry when the primary
fails with a fault worth retrying (REQ-AI-012).

Cloud is refused in two places with the same rule: when a route is saved (`route_problems`) and
again when a call is planned (`plan_call`), so a route saved before "local only" was switched on
never reaches a cloud provider. Whether the installation allows cloud at all is a value the
caller passes in (read once in config, rule 5f); nothing here reads the environment.
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum


class ProviderType(StrEnum):
    """Where a model runs (labels `ai_provider_type.<code>`)."""

    LOCAL = "local"
    AZURE_OPENAI = "azure_openai"
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    GOOGLE = "google"

    @property
    def cloud(self) -> bool:
        """Outside the installation: masking always on, terms needed, refused under local only."""
        return self is not ProviderType.LOCAL


class Health(StrEnum):
    """A provider's state from its connection test and the periodic probe (REQ-AI-009)."""

    UNTESTED = "untested"
    READY = "ready"
    UNHEALTHY = "unhealthy"


# The built-in local provider's fixed ID in every tenant: the installation's own model.
LOCAL_PROVIDER_ID = uuid.UUID("00000000-0000-7000-8000-00000000a1a1")


@dataclass(frozen=True)
class ProviderSpec:
    """What routing needs to know of one provider."""

    id: uuid.UUID
    type: ProviderType
    allowed_models: frozenset[str]
    health: Health
    terms_confirmed: bool
    # The tenant's own account (REQ-AI-007): never counted against the fair-use allowance.
    byok: bool = False


@dataclass(frozen=True)
class Target:
    """One provider and one exact model version (REQ-AI-014)."""

    provider_id: uuid.UUID
    model: str


@dataclass(frozen=True)
class RouteSpec:
    """A saved route: `feature` None is the tenant's default route."""

    feature: str | None
    primary: Target
    fallback: Target | None = None


@dataclass(frozen=True)
class Policy:
    """The rules a plan follows: the tenant's switch and the installation's."""

    local_only: bool
    cloud_allowed: bool  # the installation's setting, passed in (rule 5f)

    def permits(self, provider: ProviderSpec) -> bool:
        """Whether a call may go to this provider at all."""
        if not provider.type.cloud:
            return True
        return self.cloud_allowed and not self.local_only and provider.terms_confirmed


@dataclass(frozen=True)
class RouteProblem:
    """One reason a route cannot be saved, at its field (a labelled code)."""

    field: str
    code: str


@dataclass(frozen=True)
class CallPlan:
    """The targets to try, in order: the primary, its one retry, then the fallback."""

    primary: Target
    fallback: Target | None
    # The route the plan came from (None: no route saved, the built-in local model).
    route_feature: str | None
    from_route: bool


class NoRoute(Exception):
    """No target may serve the call; `code` is the labelled reason."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _target_problems(
    field: str,
    target: Target,
    providers: Mapping[uuid.UUID, ProviderSpec],
    policy: Policy,
) -> list[RouteProblem]:
    provider = providers.get(target.provider_id)
    if provider is None:
        return [RouteProblem(field, "ai_provider_unknown")]
    problems: list[RouteProblem] = []
    if provider.type.cloud and (policy.local_only or not policy.cloud_allowed):
        problems.append(RouteProblem(field, "ai_local_only"))
    elif provider.type.cloud and not provider.terms_confirmed:
        problems.append(RouteProblem(field, "ai_provider_terms_unconfirmed"))
    if target.model not in provider.allowed_models:
        problems.append(RouteProblem(f"{field}.model", "ai_model_not_allowed"))
    return problems


def route_problems(
    route: RouteSpec,
    providers: Mapping[uuid.UUID, ProviderSpec],
    policy: Policy,
) -> list[RouteProblem]:
    """Every reason this route cannot be saved; empty when it can (REQ-AI-006 AC3, 010, 016)."""
    problems = _target_problems("primary", route.primary, providers, policy)
    if route.fallback is not None:
        if route.fallback == route.primary:
            problems.append(RouteProblem("fallback", "ai_route_fallback_same"))
        else:
            problems += _target_problems("fallback", route.fallback, providers, policy)
    return problems


def _usable(
    target: Target | None, providers: Mapping[uuid.UUID, ProviderSpec], policy: Policy
) -> Target | None:
    if target is None:
        return None
    provider = providers.get(target.provider_id)
    if provider is None or not policy.permits(provider):
        return None
    if target.model not in provider.allowed_models:
        return None
    return target


def plan_call(
    feature: str,
    routes: Sequence[RouteSpec],
    providers: Mapping[uuid.UUID, ProviderSpec],
    policy: Policy,
    *,
    local_model: str,
) -> CallPlan:
    """The targets for one call of `feature`: its route, else the default, else local.

    A target the rules no longer permit (local only switched on after the route was saved, terms
    withdrawn, a model taken off the allowed list) is dropped: the fallback then serves, and with
    no usable target at all the call is refused with `ai_local_only` or `ai_route_unusable`.
    """
    by_feature = {r.feature: r for r in routes}
    route = by_feature.get(feature) or by_feature.get(None)
    if route is None:
        return CallPlan(Target(LOCAL_PROVIDER_ID, local_model), None, None, from_route=False)
    primary = _usable(route.primary, providers, policy)
    fallback = _usable(route.fallback, providers, policy)
    if primary is None and fallback is None:
        cloud_blocked = policy.local_only or not policy.cloud_allowed
        raise NoRoute("ai_local_only" if cloud_blocked else "ai_route_unusable")
    if primary is None:
        assert fallback is not None  # noqa: S101 - both None raised above
        return CallPlan(fallback, None, route.feature, from_route=True)
    return CallPlan(primary, fallback, route.feature, from_route=True)


class Fault(StrEnum):
    """How a provider call failed, as the gateway classifies it."""

    TIMEOUT = "timeout"
    UNAVAILABLE = "unavailable"  # a connection failure or a 5xx
    RATE_LIMITED = "rate_limited"  # a 429
    AUTH = "auth"  # a 401 or 403: the key is wrong or revoked
    REFUSED = "refused"  # a 4xx the request caused: retrying sends the same request


# Worth one more try on the same target, and then the fallback (REQ-AI-012). An auth failure or
# a refused request goes straight to the fallback: the same request would fail the same way.
RETRYABLE = frozenset({Fault.TIMEOUT, Fault.UNAVAILABLE, Fault.RATE_LIMITED})


def next_target(plan: CallPlan, tried: Sequence[tuple[Target, Fault]]) -> Target | None:
    """The next target after these failures, or None: give up (`ai_unavailable`).

    The primary is tried at most twice (one retry, retryable faults only), the fallback once.
    """
    if not tried:
        return plan.primary
    on_primary = [fault for target, fault in tried if target == plan.primary]
    if len(tried) == len(on_primary):  # still on the primary
        if len(on_primary) == 1 and on_primary[0] in RETRYABLE:
            return plan.primary
        return plan.fallback
    return None


_RATE_LIMITED = 429
_AUTH = frozenset({401, 403})
_SERVER = 500
_TIMEOUT_STATUSES = frozenset({408, 504})


def fault_of_status(status: int | None) -> Fault:
    """A provider's HTTP status as a fault; None is no answer at all (connection failure)."""
    if status is None or (status >= _SERVER and status not in _TIMEOUT_STATUSES):
        return Fault.UNAVAILABLE
    if status in _TIMEOUT_STATUSES:
        return Fault.TIMEOUT
    if status == _RATE_LIMITED:
        return Fault.RATE_LIMITED
    if status in _AUTH:
        return Fault.AUTH
    return Fault.REFUSED
