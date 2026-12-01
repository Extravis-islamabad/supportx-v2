"""A tenant's providers and routes, read for one call (REQ-AI-006, 011, 012, 016; WP-059a S1).

The rows become the pure domain's specs (`domain/routing.py`), which decides the call's targets;
this turns each target into a working `Provider`:

- the built-in local model (no row; a NULL provider on a route) is the installation's own,
  built once at start-up (`providers.provider_from`), and always there;
- a cloud provider is built per call from its row and its key, read from integrations' secret
  store (`ai_provider` owner kind), so a replaced key serves the very next call (REQ-AI-015 AC3);
  its calls go through the guarded egress client.

Whether the installation may use cloud at all is `Settings.ai_cloud_allowed`, read in config
and passed in here (rule 5f); the tenant's own switch is `ai_settings.local_only`.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from functools import partial

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.modules.ai.domain.routing import (
    LOCAL_PROVIDER_ID,
    CallPlan,
    Health,
    Policy,
    ProviderSpec,
    ProviderType,
    RouteSpec,
    Target,
    plan_call,
)
from app.modules.ai.infra.models import AiProvider, AiRoute, AiSettings
from app.modules.ai.service.cloud import CloudConfig, cloud_provider
from app.modules.ai.service.providers import Provider, ProviderNotConfigured
from app.modules.integrations import read_connector_secret
from app.shared.egress import installation_allowance, send

SECRET_OWNER = "ai_provider"  # noqa: S105 - the secret store's owner kind, not a secret


def _target(provider_id: uuid.UUID | None, model: str) -> Target:
    return Target(provider_id or LOCAL_PROVIDER_ID, model)


def route_spec(row: AiRoute) -> RouteSpec:
    """A route row as the domain reads it (a NULL provider: the built-in local model)."""
    fallback = (
        None
        if row.fallback_model is None
        else _target(row.fallback_provider_id, row.fallback_model)
    )
    return RouteSpec(row.feature, _target(row.provider_id, row.model), fallback)


def provider_spec(row: AiProvider) -> ProviderSpec:
    """A provider row as the domain reads it."""
    return ProviderSpec(
        id=row.id,
        type=ProviderType(row.type),
        allowed_models=frozenset(row.allowed_models),
        health=Health(row.health),
        terms_confirmed=row.terms_confirmed_at is not None,
        byok=row.byok,
    )


def local_spec(local: Provider) -> ProviderSpec:
    """The built-in local model: its one configured model, always ready, no terms needed."""
    return ProviderSpec(
        LOCAL_PROVIDER_ID,
        ProviderType.LOCAL,
        frozenset({local.model}),
        Health.READY,
        terms_confirmed=True,
    )


@dataclass(frozen=True)
class Routing:
    """One call's plan, with the providers it may use (rows by ID)."""

    plan: CallPlan
    providers: Mapping[uuid.UUID, ProviderSpec]
    rows: Mapping[uuid.UUID, AiProvider]


async def routing_for(
    session: AsyncSession,
    settings: Settings,
    ai_settings: AiSettings,
    feature: str,
    local: Provider,
) -> Routing:
    """The call's targets for `feature` in the session's tenant (`NoRoute` when none may serve)."""
    rows = {
        r.id: r
        for r in await session.scalars(select(AiProvider).where(AiProvider.deleted_at.is_(None)))
    }
    specs: dict[uuid.UUID, ProviderSpec] = {i: provider_spec(r) for i, r in rows.items()}
    specs[LOCAL_PROVIDER_ID] = local_spec(local)
    routes = [route_spec(r) for r in await session.scalars(select(AiRoute))]
    policy = Policy(local_only=ai_settings.local_only, cloud_allowed=settings.ai_cloud_allowed)
    plan = plan_call(feature, routes, specs, policy, local_model=local.model)
    return Routing(plan, specs, rows)


async def provider_for(
    session: AsyncSession,
    settings: Settings,
    routing: Routing,
    target: Target,
    local: Provider,
) -> Provider:
    """The working provider for one target: the local model, or a cloud one with its key."""
    if target.provider_id == LOCAL_PROVIDER_ID:
        return local
    row = routing.rows[target.provider_id]
    key = await read_connector_secret(
        session, settings, row.secret_ref, owner_kind=SECRET_OWNER, owner_id=row.id
    )
    if key is None:
        raise ProviderNotConfigured(row.type)  # no key stored, or no key ring here
    guarded = partial(
        send,
        allowance=installation_allowance(settings),
        module="ai",
        tenant_id=row.tenant_id,
    )
    config = CloudConfig(target.model, key, endpoint=row.endpoint, deployment=row.deployment)
    return cloud_provider(row.type, config, guarded)
