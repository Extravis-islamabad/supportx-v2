"""A tenant's cloud model providers (REQ-AI-006, 007, 009, 010, 015, 016, 023; WP-059a S1).

- **Who:** `ai.manage`, on the server. A tenant's own cloud account is bring-your-own-key, the
  licence feature `ai_byok` (Enterprise, REQ-AI-007), checked through the entitlement interface
  only (rule 5f); on SaaS the operator's included model is the installation's, not a row here.
- **Never cloud where it may not be:** the tenant's `local_only` and the installation's
  `ai_cloud_allowed` (read in config, passed in) refuse a save with `ai_local_only`.
- **The key** goes to integrations' secret store (owner kind `ai_provider`), never here, never
  returned (`has_key` only); a new one replaces it at once, the next call uses it (REQ-AI-015).
- **Terms (REQ-AI-010):** confirmed once per provider by an admin before any route may use it;
  the route records it (audited there), and a provider without confirmed terms serves nothing.
- **Connection test (REQ-AI-009):** one tiny call per allowed model; the provider's health and
  the reason of a failure are kept on the row. Logged and counted as the feature `health`
  (the coordinator's condition 2), so a probe never costs money unseen.
- Changes take If-Match and raise `ai.provider.changed` through the outbox.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import SESSION_TENANT_KEY
from app.core.errors import Conflict, FieldError, PermissionDenied, ValidationFailed
from app.modules import integrations, licensing
from app.modules.ai.domain.routing import Health, ProviderType, fault_of_status
from app.modules.ai.infra.models import PROVIDER_TYPES, AiProvider
from app.modules.ai.service.cloud import CloudConfig, CloudProviderError, Send, cloud_provider
from app.modules.ai.service.providers import ChatRequest, Message
from app.modules.ai.service.routing import SECRET_OWNER
from app.modules.ai.service.settings import MANAGE, settings_row
from app.modules.licensing import Feature
from app.shared.connectors.ports import SecretType
from app.shared.db.repository import Repository

BYOK = Feature.AI_BYOK
KEY_ROLE = "api_key"
NAME_MAX, URL_MAX, MODEL_MAX, KEY_MAX, REGION_MAX = 120, 500, 120, 4000, 60
MODELS_MAX = 20
PROBE = ChatRequest(feature="health", messages=(Message("user", "ping"),), max_tokens=1)


class ProviderRepository(Repository[AiProvider]):
    """Cloud providers of the session's tenant."""

    model = AiProvider


@dataclass(frozen=True)
class ProviderView:
    """A provider as the settings page shows it: never the key, only whether one is set."""

    row: AiProvider

    @property
    def has_key(self) -> bool:
        """Whether a key is stored (its value is never read back out)."""
        return self.row.secret_ref is not None


def _tenant(session: AsyncSession) -> uuid.UUID:
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    return tenant


def _problem(field: str, code: str) -> FieldError:
    return FieldError(field=f"body.{field}", code=code, message_key=f"errors.field.{code}")


def _text(values: Mapping[str, Any], key: str, limit: int) -> str | None:
    value = values.get(key)
    if value is None:
        return None
    text = str(value).strip()
    return text[:limit] if text else None


def _identity(
    values: Mapping[str, Any], out: dict[str, Any], *, creating: bool
) -> list[FieldError]:
    problems: list[FieldError] = []
    if creating or "type" in values:
        if values.get("type") in PROVIDER_TYPES:
            out["type"] = values["type"]
        else:
            problems.append(_problem("type", "ai_provider_type_unknown"))
    if creating or "name" in values:
        name = _text(values, "name", NAME_MAX)
        if name is None:
            problems.append(_problem("name", "required"))
        else:
            out["name"] = name
    return problems


def _connection(values: Mapping[str, Any], out: dict[str, Any]) -> list[FieldError]:
    problems: list[FieldError] = []
    if "endpoint" in values:
        endpoint = _text(values, "endpoint", URL_MAX)
        if endpoint is not None and not endpoint.startswith("https://"):
            problems.append(_problem("endpoint", "ai_provider_endpoint_https"))
        out["endpoint"] = endpoint
    for key, limit in (("region", REGION_MAX), ("deployment", MODEL_MAX)):
        if key in values:
            out[key] = _text(values, key, limit)
    for key in ("no_training", "zero_retention"):
        if key in values:
            out[key] = bool(values[key])
    return problems


def _models(values: Mapping[str, Any], out: dict[str, Any], *, creating: bool) -> list[FieldError]:
    if not creating and "allowed_models" not in values:
        return []
    raw = values.get("allowed_models") or []
    models = sorted({str(m).strip()[:MODEL_MAX] for m in raw if str(m).strip()})
    out["allowed_models"] = models
    if 1 <= len(models) <= MODELS_MAX:
        return []
    return [_problem("allowed_models", "ai_provider_models_count")]


def _azure(out: dict[str, Any], *, creating: bool) -> list[FieldError]:
    """Azure OpenAI is addressed by its resource and its deployment: both needed to add one."""
    if not creating or out.get("type") != ProviderType.AZURE_OPENAI.value:
        return []
    return [_problem(key, "required") for key in ("endpoint", "deployment") if not out.get(key)]


def checked(values: Mapping[str, Any], *, creating: bool) -> dict[str, Any]:
    """The editable fields, each problem named at its field (pure: no I/O)."""
    out: dict[str, Any] = {}
    problems = (
        _identity(values, out, creating=creating)
        + _connection(values, out)
        + _models(values, out, creating=creating)
    )
    problems += _azure(out, creating=creating)
    if problems:
        raise ValidationFailed(errors=problems)
    return out


async def _may_add_cloud(session: AsyncSession, settings: Settings) -> None:
    """Bring-your-own-key on the plan, and cloud allowed here and for the tenant."""
    if not settings.ai_cloud_allowed or (await settings_row(session)).local_only:
        raise PermissionDenied(code="ai_local_only")
    await licensing.require_feature(_tenant(session), BYOK)


async def _name_taken(session: AsyncSession, name: str, other: uuid.UUID | None) -> bool:
    found = await session.scalar(
        select(AiProvider.id).where(
            func.lower(AiProvider.name) == name.lower(),
            AiProvider.deleted_at.is_(None),
            *([AiProvider.id != other] if other else []),
        )
    )
    return found is not None


MASK_CHARACTERS = frozenset("*•●·")


def _key(value: str | None) -> str | None:
    """A new key, or None (keep the stored one). Never a mask typed as a key (as #657)."""
    if value is None or not value.strip():
        return None
    if len(value) > KEY_MAX:
        raise ValidationFailed(errors=[_problem("api_key", "too_long")])
    if set(value.strip()) <= MASK_CHARACTERS:
        raise ValidationFailed(errors=[_problem("api_key", "ai_provider_key_masked")])
    return value.strip()


async def _store_key(session: AsyncSession, settings: Settings, row: AiProvider, key: str) -> None:
    row.secret_ref = await integrations.store_connector_secret(
        session,
        settings,
        owner_kind=SECRET_OWNER,
        owner_id=row.id,
        role=KEY_ROLE,
        secret_type=SecretType.API_TOKEN.value,
        value=key,
    )
    row.health = Health.UNTESTED.value  # a new key is not yet proven
    await session.flush()


def _require_manage(holds: bool) -> None:  # noqa: FBT001 - the subject's answer
    if not holds:
        raise PermissionDenied(params={"permission": MANAGE})


async def list_providers(session: AsyncSession) -> list[ProviderView]:
    """The tenant's cloud providers, oldest first (the local model is shown by the page)."""
    rows = await session.scalars(
        select(AiProvider)
        .where(AiProvider.deleted_at.is_(None))
        .order_by(AiProvider.created_at, AiProvider.id)
    )
    return [ProviderView(r) for r in rows]


async def create_provider(
    session: AsyncSession,
    settings: Settings,
    values: Mapping[str, Any],
    *,
    api_key: str | None,
    holds_manage: bool,
) -> ProviderView:
    """A new provider (`ai.manage`, `ai_byok`, cloud allowed); its key into the secret store."""
    _require_manage(holds_manage)
    await _may_add_cloud(session, settings)
    fields = checked(values, creating=True)
    if await _name_taken(session, fields["name"], None):
        raise Conflict(code="ai_provider_name_taken")
    row = await ProviderRepository(session).add(AiProvider(**fields))
    key = _key(api_key)
    if key is not None:
        await _store_key(session, settings, row, key)
    return ProviderView(row)


async def update_provider(  # noqa: PLR0913 - the row, its changes, the key and the version
    session: AsyncSession,
    settings: Settings,
    provider_id: uuid.UUID,
    values: Mapping[str, Any],
    *,
    api_key: str | None,
    expected_version: int,
    holds_manage: bool,
) -> ProviderView:
    """Change a provider; a new key replaces the stored one, and the next call uses it."""
    _require_manage(holds_manage)
    await _may_add_cloud(session, settings)
    fields = checked(values, creating=False)
    fields.pop("type", None)  # a provider's type never changes: add another instead
    if "name" in fields and await _name_taken(session, fields["name"], provider_id):
        raise Conflict(code="ai_provider_name_taken")
    row = await ProviderRepository(session).update(
        provider_id, expected_version=expected_version, changes=fields
    )
    key = _key(api_key)
    if key is not None:
        await _store_key(session, settings, row, key)
    return ProviderView(row)


async def remove_provider(
    session: AsyncSession, provider_id: uuid.UUID, *, expected_version: int, holds_manage: bool
) -> None:
    """Remove a provider (soft) and forget its key. A route still naming it is refused first."""
    _require_manage(holds_manage)
    from app.modules.ai.infra.models import AiRoute  # noqa: PLC0415 - avoid a cycle at import

    used = await session.scalar(
        select(AiRoute.id).where(
            (AiRoute.provider_id == provider_id) | (AiRoute.fallback_provider_id == provider_id)
        )
    )
    if used is not None:
        raise Conflict(code="ai_provider_in_use")
    row = await ProviderRepository(session).soft_delete(
        provider_id, expected_version=expected_version
    )
    await integrations.forget_connector_secrets(session, owner_kind=SECRET_OWNER, owner_id=row.id)


async def confirm_terms(
    session: AsyncSession,
    provider_id: uuid.UUID,
    *,
    expected_version: int,
    user_id: uuid.UUID,
    holds_manage: bool,
) -> ProviderView:
    """An admin confirms the provider's data terms and region (REQ-AI-010); the route audits."""
    _require_manage(holds_manage)
    row = await ProviderRepository(session).update(
        provider_id,
        expected_version=expected_version,
        changes={"terms_confirmed_at": datetime.now(UTC), "terms_confirmed_by": user_id},
    )
    return ProviderView(row)


async def test_provider(
    session: AsyncSession, settings: Settings, provider_id: uuid.UUID, send: Send
) -> str | None:
    """One one-token call per allowed model; None when every one answers, else the reason.

    The provider's health and its failure reason are kept on the row (REQ-AI-009 AC1, AC2).
    """
    row = await ProviderRepository(session).get(provider_id)
    key = await integrations.read_connector_secret(
        session, settings, row.secret_ref, owner_kind=SECRET_OWNER, owner_id=row.id
    )
    reason: str | None = None
    if key is None:
        reason = "ai_provider_no_key"
    else:
        for model in row.allowed_models:
            config = CloudConfig(model, key, endpoint=row.endpoint, deployment=row.deployment)
            try:
                await cloud_provider(row.type, config, send).chat(PROBE)
            except CloudProviderError as error:
                reason = f"ai_provider_{fault_of_status(error.status).value}"
                break
    row.health = (Health.READY if reason is None else Health.UNHEALTHY).value
    row.health_checked_at = datetime.now(UTC)
    row.health_failure_code = reason
    await session.flush()
    return reason
