"""A tenant's routes: the default and per-feature overrides (REQ-AI-011, 012, 014; WP-059a S1).

- `ai.manage`. A route names an exact model on a provider (NULL: the built-in local model) and
  may name a fallback. Saving checks the domain's rules (`route_problems`): an allowed model,
  confirmed terms for a cloud provider, and no cloud under local only or on an installation
  without cloud (REQ-AI-006 AC3, 010, 016). Each problem is named at its field.
- Changing a route's model keeps the one it had as `previous_model`; rolling back swaps them
  (REQ-AI-014 AC3). The route itself is audited by the API.
- A feature with no override follows the default; one with an override keeps it when the
  default changes (REQ-AI-011 AC1, AC2). Removing an override returns it to the default.
"""

import uuid
from collections.abc import Mapping
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import Conflict, FieldError, NotFound, PermissionDenied, ValidationFailed
from app.modules.ai.domain.features import BY_CODE
from app.modules.ai.domain.routing import (
    LOCAL_PROVIDER_ID,
    Policy,
    RouteSpec,
    Target,
    route_problems,
)
from app.modules.ai.infra.models import AiProvider, AiRoute
from app.modules.ai.service.providers import Provider
from app.modules.ai.service.routing import local_spec, provider_spec, route_spec
from app.modules.ai.service.settings import MANAGE, session_tenant, settings_row


def _problem(field: str, code: str) -> FieldError:
    return FieldError(field=f"body.{field}", code=code, message_key=f"errors.field.{code}")


def _uuid(value: object) -> uuid.UUID | None:
    if value is None:
        return None
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return uuid.UUID(int=0)  # never a provider: refused as unknown by route_problems


def _target(values: Mapping[str, Any], prefix: str) -> Target | None:
    model = values.get(f"{prefix}model")
    if model is None:
        return None
    provider = _uuid(values.get(f"{prefix}provider_id"))
    return Target(provider or LOCAL_PROVIDER_ID, str(model).strip())


async def _specs(session: AsyncSession, local: Provider) -> dict[uuid.UUID, Any]:
    rows = await session.scalars(select(AiProvider).where(AiProvider.deleted_at.is_(None)))
    specs = {r.id: provider_spec(r) for r in rows}
    specs[LOCAL_PROVIDER_ID] = local_spec(local)
    return specs


async def list_routes(session: AsyncSession) -> list[AiRoute]:
    """The default route first, then the overrides by feature."""
    rows = list(await session.scalars(select(AiRoute)))
    return sorted(rows, key=lambda r: (r.feature is not None, r.feature or ""))


async def _row(session: AsyncSession, feature: str | None) -> AiRoute | None:
    found: AiRoute | None = await session.scalar(
        select(AiRoute).where(
            AiRoute.feature.is_(None) if feature is None else AiRoute.feature == feature
        )
    )
    return found


async def set_route(  # noqa: PLR0913 - the route's parts, explicit
    session: AsyncSession,
    settings: Settings,
    local: Provider,
    feature: str | None,
    values: Mapping[str, Any],
    *,
    expected_version: int | None,
    holds_manage: bool,
) -> AiRoute:
    """Save the default route (`feature` None) or a feature's override, checked as a whole."""
    if not holds_manage:
        raise PermissionDenied(params={"permission": MANAGE})
    if feature is not None and feature not in BY_CODE:
        raise NotFound(code="ai_feature_unknown")
    primary = _target(values, "")
    if primary is None or not primary.model:
        raise ValidationFailed(errors=[_problem("model", "required")])
    route = RouteSpec(feature, primary, _target(values, "fallback_"))
    policy = Policy(
        local_only=(await settings_row(session)).local_only,
        cloud_allowed=settings.ai_cloud_allowed,
    )
    problems = route_problems(route, await _specs(session, local), policy)
    if problems:
        raise ValidationFailed(errors=[_problem(p.field, p.code) for p in problems])
    row = await _row(session, feature)
    if row is None:
        if expected_version is not None:
            raise Conflict(code="version_conflict")
        row = AiRoute(tenant_id=session_tenant(session), feature=feature)
        session.add(row)
    elif expected_version != row.version:
        raise Conflict(
            code="version_conflict",
            params={"expected_version": expected_version, "current_version": row.version},
        )
    else:
        row.version += 1
    _apply(row, route)
    await session.flush()
    return row


def _apply(row: AiRoute, route: RouteSpec) -> None:
    def stored(target: Target) -> uuid.UUID | None:
        return None if target.provider_id == LOCAL_PROVIDER_ID else target.provider_id

    if row.model is not None and (row.model, row.provider_id) != (
        route.primary.model,
        stored(route.primary),
    ):
        row.previous_model = row.model  # what a rollback restores (REQ-AI-014 AC3)
    row.provider_id = stored(route.primary)
    row.model = route.primary.model
    row.fallback_provider_id = None if route.fallback is None else stored(route.fallback)
    row.fallback_model = None if route.fallback is None else route.fallback.model


async def roll_back(  # noqa: PLR0913 - the route, its version and the caller's facts
    session: AsyncSession,
    settings: Settings,
    local: Provider,
    feature: str | None,
    *,
    expected_version: int,
    holds_manage: bool,
) -> AiRoute:
    """Back to the model the route had before (REQ-AI-014 AC3), checked like any save."""
    row = await _row(session, feature)
    if row is None or row.previous_model is None:
        raise Conflict(code="ai_route_nothing_to_roll_back")
    spec = route_spec(row)
    values: dict[str, Any] = {
        "model": row.previous_model,
        "provider_id": row.provider_id,
        **(
            {}
            if spec.fallback is None
            else {
                "fallback_model": row.fallback_model,
                "fallback_provider_id": row.fallback_provider_id,
            }
        ),
    }
    return await set_route(
        session,
        settings,
        local,
        feature,
        values,
        expected_version=expected_version,
        holds_manage=holds_manage,
    )


async def remove_override(
    session: AsyncSession, feature: str, *, expected_version: int, holds_manage: bool
) -> None:
    """A feature follows the default route again (the default itself is never removed)."""
    if not holds_manage:
        raise PermissionDenied(params={"permission": MANAGE})
    row = await _row(session, feature)
    if row is None:
        raise NotFound(code="ai_route_not_found")
    if row.version != expected_version:
        raise Conflict(code="version_conflict")
    await session.delete(row)
    await session.flush()
