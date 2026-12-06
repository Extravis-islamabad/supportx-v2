"""A connection's problem policy, and its webhook secret (WP-053 S7a; `monitoring.manage`).

- **One policy per connection.** Its rules are codes and IDs only (`rule_problems` refuses
  anything else). Changes take If-Match; the route audits each; `PolicyChanged` says what (never
  the rules' contents).
- **Enabling it** needs a service account that is one (identity_access's `service_account_ids`)
  and holds every right the entry point checks (`REQUIRED_RIGHTS`, lane A's #647 notes): a
  labelled refusal names the missing ones, so incidents are never refused one by one at run time.
  A template is required too (the incident is made from it).
- **The rules (D-194, Release 1's basic scope)** are exactly a severity → priority map, a MonetX
  host group → support group map with a fallback group, the template and whether recovery
  resolves an untouched incident (on by default). Every group named must be a live support group
  of the tenant (`group_not_found` otherwise); priorities must be work items' codes. Simulating a
  policy is outside the basic scope (the domain keeps it dormant).
- **The default site (INT-045, 0227)**: the incident's site when none of the problem's MonetX
  groups maps to one through the connection's `site_map`. A live site of the tenant, checked
  through organization's public port on save (`site_not_found` otherwise; rule e, no FK).
- **The webhook secret** is made here (32 random bytes), stored in integrations' secret store
  under this connection, and shown **once** in the answer. A new one keeps the previous valid for
  a day (two-secret rotation), so MonetX can be updated without a missed delivery.
"""

import secrets as random
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import SESSION_TENANT_KEY
from app.core.errors import Conflict, FieldError, NotFound, ValidationFailed
from app.modules import integrations, licensing, organization
from app.modules.identity_access import service_account_ids, subject_for
from app.modules.monitoring_integrations.domain import problems as rules
from app.modules.monitoring_integrations.events import (
    ConnectionChanged,
    PolicyChange,
    PolicyChanged,
)
from app.modules.monitoring_integrations.infra.models import (
    MonitoringConnection,
    MonitoringPolicy,
)
from app.modules.monitoring_integrations.service.connections import (
    FEATURE,
    OWNER_KIND,
    ConnectionRepository,
)
from app.modules.monitoring_integrations.service.problems import (
    WEBHOOK_PREVIOUS_ROLE,
    WEBHOOK_ROLE,
)
from app.shared.connectors.ports import SecretType
from app.shared.db.repository import Repository
from app.shared.events import record_event

NAME_MAX = 120
ROTATION_OVERLAP = timedelta(days=1)
SECRET_BYTES = 32
MISSING_RIGHTS = "monitoring_service_account_rights"  # labelled: names the missing rights
NOT_SERVICE_ACCOUNT = "monitoring_not_a_service_account"
TEMPLATE_REQUIRED = "monitoring_policy_template_required"


class PolicyRepository(Repository[MonitoringPolicy]):
    """Policies of the session's tenant."""

    model = MonitoringPolicy


@dataclass(frozen=True)
class PolicyView:
    """A policy as the API shows it."""

    id: uuid.UUID
    connection_id: uuid.UUID
    name: str
    rules: dict[str, Any]
    enabled: bool
    service_account_id: uuid.UUID | None
    default_requester_id: uuid.UUID | None
    default_site_id: uuid.UUID | None
    version: int

    @classmethod
    def of(cls, row: MonitoringPolicy) -> "PolicyView":
        """The view of a row."""
        return cls(
            id=row.id,
            connection_id=row.connection_id,
            name=row.name,
            rules=dict(row.rules or {}),
            enabled=row.enabled,
            service_account_id=row.service_account_id,
            default_requester_id=row.default_requester_id,
            default_site_id=row.default_site_id,
            version=row.version,
        )


def _tenant(session: AsyncSession) -> uuid.UUID:
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    return tenant


def _problem(field: str, code: str, **params: str) -> FieldError:
    return FieldError(
        field=f"body.{field}", code=code, message_key=f"errors.field.{code}", params=dict(params)
    )


def _checked_rules(raw: object) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ValidationFailed(errors=[_problem("rules", "invalid_value")])
    found = rules.rule_problems(raw)
    if found:
        raise ValidationFailed(errors=[_problem(f"rules.{f}", c) for f, c in found])
    return dict(raw)


async def _check_groups(session: AsyncSession, checked: Mapping[str, Any]) -> None:
    """Every support group the rules name is a live one of this tenant (RLS), or 422 naming where.

    Checked on every save: a group disabled later makes the entry point refuse (`group_gone`),
    kept on the problem's row, and the admin screen shows it.
    """
    named = rules.group_ids(checked)
    live = await organization.active_groups(session, frozenset(named))
    errors = [
        _problem(f"rules.group_map.{host}", "group_not_found")
        for host, target in (checked.get("group_map") or {}).items()
        if uuid.UUID(str(target)) not in live
    ]
    fallback = checked.get("fallback_group_id")
    if fallback and uuid.UUID(str(fallback)) not in live:
        errors.append(_problem("rules.fallback_group_id", "group_not_found"))
    if errors:
        raise ValidationFailed(errors=errors)


async def _check_site(session: AsyncSession, site_id: uuid.UUID | None) -> None:
    """The default site is a live site of this tenant (RLS), or 422 `site_not_found`."""
    if site_id is not None and site_id not in await organization.existing_unit_ids(
        session, "site", [site_id]
    ):
        raise ValidationFailed(errors=[_problem("default_site_id", "site_not_found")])


async def _connection(session: AsyncSession, connection_id: uuid.UUID) -> MonitoringConnection:
    row = await ConnectionRepository(session).get(connection_id)
    if row.deleted_at is not None:
        raise NotFound(code="monitoring_connection_not_found")
    return row


async def _live(session: AsyncSession, connection_id: uuid.UUID) -> MonitoringPolicy | None:
    found: MonitoringPolicy | None = await session.scalar(
        select(MonitoringPolicy).where(
            MonitoringPolicy.connection_id == connection_id,
            MonitoringPolicy.deleted_at.is_(None),
        )
    )
    return found


async def _check_enable(session: AsyncSession, row: MonitoringPolicy) -> None:
    """Refuse enabling without a template, a real service account, or its rights (labelled)."""
    if rules.policy_from(row.rules or {}).template_id is None:
        raise ValidationFailed(errors=[_problem("rules.template_id", TEMPLATE_REQUIRED)])
    account = row.service_account_id
    if account is None or account not in await service_account_ids(session, [account]):
        raise ValidationFailed(errors=[_problem("service_account_id", NOT_SERVICE_ACCOUNT)])
    subject = await subject_for(session, _tenant(session), account)
    missing = rules.missing_rights(r for r in rules.REQUIRED_RIGHTS if subject.holds(r))
    if missing:
        raise ValidationFailed(
            errors=[_problem("service_account_id", MISSING_RIGHTS, rights=",".join(missing))]
        )


async def get_policy(session: AsyncSession, connection_id: uuid.UUID) -> PolicyView | None:
    """The connection's policy, or None."""
    await _connection(session, connection_id)
    row = await _live(session, connection_id)
    return PolicyView.of(row) if row is not None else None


def _fields(values: Mapping[str, Any]) -> dict[str, Any]:
    """The policy fields to store, or 422 (codes only)."""
    fields: dict[str, Any] = {}
    if "name" in values:
        fields["name"] = str(values["name"] or "").strip()
        if not 1 <= len(fields["name"]) <= NAME_MAX:
            raise ValidationFailed(errors=[_problem("name", "invalid_value")])
    if "rules" in values:
        fields["rules"] = _checked_rules(values["rules"])
    for key in ("service_account_id", "default_requester_id", "default_site_id"):
        if key in values:
            fields[key] = uuid.UUID(str(values[key])) if values[key] else None
    if "enabled" in values:
        fields["enabled"] = bool(values["enabled"])
    return fields


async def save_policy(
    session: AsyncSession,
    connection_id: uuid.UUID,
    values: Mapping[str, Any],
    *,
    expected_version: int | None,
) -> PolicyView:
    """Create the connection's policy (no version) or change it (If-Match)."""
    await licensing.require_feature(_tenant(session), FEATURE)
    await _connection(session, connection_id)
    fields = _fields(values)
    if "rules" in fields:
        await _check_groups(session, fields["rules"])
    if "default_site_id" in fields:
        await _check_site(session, fields["default_site_id"])
    existing = await _live(session, connection_id)
    change: PolicyChange
    if existing is None:
        if expected_version is not None:
            raise NotFound(code="monitoring_policy_not_found")
        if "name" not in fields:
            raise ValidationFailed(errors=[_problem("name", "required")])
        row = await PolicyRepository(session).add(
            MonitoringPolicy(connection_id=connection_id, **{"rules": {}, **fields})
        )
        change = "added"
    else:
        if expected_version is None:
            raise Conflict(code="monitoring_policy_exists")
        row = await PolicyRepository(session).update(
            existing.id, expected_version=expected_version, changes=fields
        )
        change = "changed"
    if row.enabled:
        await _check_enable(session, row)  # the whole transaction rolls back if refused
    await _event(session, row, change)
    return PolicyView.of(row)


async def remove_policy(
    session: AsyncSession, connection_id: uuid.UUID, *, expected_version: int
) -> None:
    """Stop making incidents from this connection's problems (kept problems stay)."""
    existing = await _live(session, connection_id)
    if existing is None:
        raise NotFound(code="monitoring_policy_not_found")
    row = await PolicyRepository(session).soft_delete(
        existing.id, expected_version=expected_version
    )
    await _event(session, row, "removed")


async def _event(session: AsyncSession, row: MonitoringPolicy, change: PolicyChange) -> None:
    await record_event(
        session,
        PolicyChanged(
            connection_id=row.connection_id,
            policy_id=row.id,
            change=change,
            enabled=row.enabled,
            version=row.version,
        ),
        aggregate_id=row.id,
        aggregate_version=row.version,
    )


@dataclass(frozen=True)
class NewWebhookSecret:
    """The secret, shown once, and until when the previous one still works."""

    secret: str
    previous_valid_until: datetime | None
    version: int  # the connection's new version (its ETag)


async def rotate_webhook_secret(
    session: AsyncSession, settings: Settings, connection_id: uuid.UUID, *, expected_version: int
) -> NewWebhookSecret:
    """A new webhook secret (shown once); the previous one works for a day more."""
    await licensing.require_feature(_tenant(session), FEATURE)
    row = await ConnectionRepository(session).update(
        connection_id, expected_version=expected_version, changes={}
    )
    now = datetime.now(UTC)
    value = random.token_urlsafe(SECRET_BYTES)
    previous_until: datetime | None = None
    if row.webhook_secret_ref is not None:
        current = await integrations.read_connector_secret(
            session, settings, row.webhook_secret_ref, owner_kind=OWNER_KIND, owner_id=row.id
        )
        if current:
            row.webhook_previous_ref = await integrations.store_connector_secret(
                session,
                settings,
                owner_kind=OWNER_KIND,
                owner_id=row.id,
                role=WEBHOOK_PREVIOUS_ROLE,
                secret_type=SecretType.API_TOKEN.value,
                value=current,
            )
            previous_until = now + ROTATION_OVERLAP
            row.webhook_previous_until = previous_until
    row.webhook_secret_ref = await integrations.store_connector_secret(
        session,
        settings,
        owner_kind=OWNER_KIND,
        owner_id=row.id,
        role=WEBHOOK_ROLE,
        secret_type=SecretType.API_TOKEN.value,
        value=value,
    )
    await session.flush()
    # The connection's view changes (`has_webhook_secret`, its version): the settings page hears
    # the tenant-wide signal and refetches. Never the secret.
    await record_event(
        session,
        ConnectionChanged(connection_id=row.id, change="changed", version=row.version),
        aggregate_id=row.id,
        aggregate_version=row.version,
    )
    return NewWebhookSecret(value, previous_until, row.version)


__all__ = [
    "MISSING_RIGHTS",
    "NOT_SERVICE_ACCOUNT",
    "TEMPLATE_REQUIRED",
    "NewWebhookSecret",
    "PolicyView",
    "get_policy",
    "remove_policy",
    "rotate_webhook_secret",
    "save_policy",
]
