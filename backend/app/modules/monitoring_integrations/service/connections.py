"""MonetX connections (WP-053 S6; REQ-INT-040): set up, test, change and remove.

- `monitoring.manage` (the coordinator's Q2: this module's own right) and the licence feature
  `monetx_integration`, checked on the server (rule f).
- The API token goes to integrations' secrets store; this module keeps only the reference, and
  no answer ever carries the token (`has_secret` says whether one is set).
- Changes take If-Match; every change is audited by the route and emits `ConnectionChanged`.
- Link templates (REQ-INT-047): optional, checked by `domain.links.template_ok` against the
  connection's own address (also when only the address changes); empty is stored as None.
- A connection test is one read (GET). Its failure is a labelled reason, e.g.
  `monitoring_address_blocked` when the installation's outbound rules refuse the address (a
  private MonetX from a hosted installation, until the relay exists, D-172).
"""

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import func, select
from sqlalchemy import true as sa_true
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import SESSION_TENANT_KEY
from app.core.errors import Conflict, FieldError, NotFound, ValidationFailed
from app.modules import cmdb, integrations, licensing
from app.modules.licensing import Feature
from app.modules.monitoring_integrations.domain.links import (
    DEVICE_PLACEHOLDER,
    PROBLEM_PLACEHOLDER,
    TEMPLATE_INVALID,
    clean_template,
    template_ok,
)
from app.modules.monitoring_integrations.domain.monitoring import (
    NO_SECRET,
    UnmappedGroup,
    kind_map_problems,
    unmapped_groups,
)
from app.modules.monitoring_integrations.events import ConnectionChange, ConnectionChanged
from app.modules.monitoring_integrations.infra.models import (
    MonitoredDevice,
    MonitoringConnection,
    MonitoringProblem,
)
from app.modules.monitoring_integrations.infra.monetx_client import (
    EgressTransport,
    MonetXClient,
    MonetXTransport,
    MonitoringUnavailableError,
)
from app.shared.connectors.ports import SecretType
from app.shared.db.repository import Repository
from app.shared.egress import installation_allowance
from app.shared.events import record_event

MANAGE = "monitoring.manage"
FEATURE = Feature.MONETX_INTEGRATION
OWNER_KIND = "monitoring_connection"
TOKEN_ROLE = "api_token"  # noqa: S105 - a role code
NAME_MAX, URL_MAX, TOKEN_MAX, SITE_MAP_MAX = 120, 500, 4000, 500
# A link template's field and the one placeholder it may hold (REQ-INT-047).
TEMPLATES: dict[str, str] = {
    "problem_url_template": PROBLEM_PLACEHOLDER,
    "device_url_template": DEVICE_PLACEHOLDER,
}

TransportFactory = Callable[[MonitoringConnection, str, Settings], MonetXTransport]


def _egress(row: MonitoringConnection, token: str, settings: Settings) -> MonetXTransport:
    return EgressTransport(
        base_url=row.base_url,
        token=token,
        allowance=installation_allowance(settings),
        tenant_id=row.tenant_id,
    )


_FACTORY: list[TransportFactory] = [_egress]


def set_transport_factory(factory: TransportFactory | None) -> None:
    """Tests only: a stand-in MonetX (tests/monetx_fake.py); None restores egress."""
    _FACTORY[:] = [factory or _egress]


class ConnectionRepository(Repository[MonitoringConnection]):
    """Connections of the session's tenant."""

    model = MonitoringConnection


@dataclass(frozen=True)
class ConnectionView:
    """A connection as the API shows it: never the token."""

    id: uuid.UUID
    tenant_id: uuid.UUID
    name: str
    base_url: str
    enabled: bool
    has_secret: bool
    has_webhook_secret: bool
    site_map: dict[str, str]
    device_kinds: dict[str, str]
    link_kinds: dict[str, str]
    last_run_at: datetime | None
    last_error_code: str | None
    problem_url_template: str | None
    device_url_template: str | None
    version: int

    @classmethod
    def of(cls, row: MonitoringConnection) -> "ConnectionView":
        """The view of a row."""
        return cls(
            id=row.id,
            tenant_id=row.tenant_id,
            name=row.name,
            base_url=row.base_url,
            enabled=row.enabled,
            has_secret=row.secret_ref is not None,
            has_webhook_secret=row.webhook_secret_ref is not None,
            site_map={str(k): str(v) for k, v in (row.site_map or {}).items()},
            device_kinds={str(k): str(v) for k, v in (row.device_kinds or {}).items()},
            link_kinds={str(k): str(v) for k, v in (row.link_kinds or {}).items()},
            last_run_at=row.last_run_at,
            last_error_code=row.last_error_code,
            problem_url_template=row.problem_url_template,
            device_url_template=row.device_url_template,
            version=row.version,
        )


def webhook_url(settings: Settings, tenant_id: uuid.UUID, connection_id: uuid.UUID) -> str:
    """Where MonetX posts this connection's problems (S7a): the API on the console's origin.

    Not a secret (it names the tenant and the connection); the signing secret is. Shown on the
    connection for the MonetX admin to copy.
    """
    parts = urlsplit(settings.console_url)
    return f"{parts.scheme}://{parts.netloc}/api/v1/monitoring/webhooks/{tenant_id}/{connection_id}"


def _tenant(session: AsyncSession) -> uuid.UUID:
    tenant: uuid.UUID = session.info[SESSION_TENANT_KEY].tenant_id
    return tenant


def _problem(field: str, code: str) -> FieldError:
    return FieldError(field=f"body.{field}", code=code, message_key=f"errors.field.{code}")


def _url_problem(url: str, http_hosts: frozenset[str]) -> str | None:
    """Why an address can't be MonetX's, or None.

    Plain http only to a host the installation lists by name (a dev or test receiver), as egress
    decides at send time: anywhere else the token would travel in clear (lane C, 12-15).
    """
    if not _url_ok(url):
        return "monitoring_base_url_invalid"
    parts = urlsplit(url)
    host = (parts.hostname or "").lower().rstrip(".")
    if parts.scheme == "http" and host not in http_hosts:
        return "monitoring_base_url_insecure"
    return None


def _url_ok(url: str) -> bool:
    parts = urlsplit(url)
    return (
        len(url) <= URL_MAX
        and parts.scheme in {"https", "http"}
        and bool(parts.hostname)
        and not (parts.username or parts.password or parts.query or parts.fragment)
    )


def _site_map(raw: object) -> dict[str, str] | None:
    """The admin's group → site map with site IDs as UUIDs, or None when it isn't one."""
    if not isinstance(raw, Mapping) or len(raw) > SITE_MAP_MAX:
        return None
    site_map: dict[str, str] = {}
    for group, site in raw.items():
        try:
            site_map[str(group)[:200]] = str(uuid.UUID(str(site)))
        except ValueError:
            return None
    return site_map


def _templates(
    values: Mapping[str, Any], out: dict[str, Any], current: MonitoringConnection | None
) -> list[FieldError]:
    """Clean the link templates into `out`; the problems with them (REQ-INT-047).

    Checked against the address the connection will have: a changed address re-checks the
    stored templates too, so a link never points at a host the connection no longer reads.
    """
    base_url = out.get("base_url", current.base_url if current is not None else None)
    problems: list[FieldError] = []
    for field, placeholder in TEMPLATES.items():
        if field in values:
            out[field] = clean_template(values[field])
            template = out[field]
        elif "base_url" in out and current is not None:
            template = getattr(current, field)
        else:
            continue
        if template is not None and not (base_url and template_ok(template, base_url, placeholder)):
            problems.append(_problem(field, TEMPLATE_INVALID))
    return problems


def _checked(
    values: Mapping[str, Any],
    current: MonitoringConnection | None = None,
    *,
    http_hosts: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """The fields to store, or 422 with every problem (codes only)."""
    problems: list[FieldError] = []
    out: dict[str, Any] = {}
    if "name" in values:
        out["name"] = str(values["name"] or "").strip()
        if not 1 <= len(out["name"]) <= NAME_MAX:
            problems.append(_problem("name", "invalid_value"))
    if "base_url" in values:
        out["base_url"] = str(values["base_url"] or "").strip().rstrip("/")
        if (code := _url_problem(out["base_url"], http_hosts)) is not None:
            problems.append(_problem("base_url", code))
    if "site_map" in values:
        site_map = _site_map(values["site_map"] or {})
        if site_map is None:
            problems.append(_problem("site_map", "invalid_value"))
        else:
            out["site_map"] = site_map
    if "enabled" in values:
        out["enabled"] = bool(values["enabled"])
    if not any(p.field == "body.base_url" for p in problems):
        problems.extend(_templates(values, out, current))
    if problems:
        raise ValidationFailed(errors=problems)
    return out


async def _check_kind_maps(
    session: AsyncSession, values: Mapping[str, Any], out: dict[str, Any]
) -> None:
    """The admin's kind maps (REQ-CMDB-013, 0252): each target an existing type, or 422."""
    if "device_kinds" not in values and "link_kinds" not in values:
        return
    ci_types, link_types = await cmdb.monitoring_targets(session)
    problems: list[FieldError] = []
    for field, allowed in (("device_kinds", ci_types), ("link_kinds", link_types)):
        if field not in values:
            continue
        found = kind_map_problems(values[field] or {}, allowed)
        problems += [_problem(field, code) for code in found]
        if not found:
            out[field] = dict(values[field] or {})
    if problems:
        raise ValidationFailed(errors=problems)


async def _name_taken(session: AsyncSession, name: str, other: uuid.UUID | None) -> bool:
    query = select(MonitoringConnection.id).where(
        func.lower(MonitoringConnection.name) == name.lower(),
        MonitoringConnection.deleted_at.is_(None),
    )
    if other is not None:
        query = query.where(MonitoringConnection.id != other)
    return await session.scalar(query.limit(1)) is not None


def _check_token(token: str | None) -> str | None:
    if token is None:
        return None
    value = token.strip()
    if not 1 <= len(value) <= TOKEN_MAX:
        raise ValidationFailed(errors=[_problem("token", "invalid_value")])
    return value


async def list_connections(session: AsyncSession) -> list[ConnectionView]:
    """The tenant's connections, oldest first."""
    rows = await session.scalars(
        select(MonitoringConnection)
        .where(MonitoringConnection.deleted_at.is_(None))
        .order_by(MonitoringConnection.created_at, MonitoringConnection.id)
    )
    return [ConnectionView.of(r) for r in rows]


async def get_connection(session: AsyncSession, connection_id: uuid.UUID) -> ConnectionView:
    """One connection (404 when gone)."""
    return ConnectionView.of(await ConnectionRepository(session).get(connection_id))


async def create_connection(
    session: AsyncSession, settings: Settings, values: Mapping[str, Any], *, token: str | None
) -> ConnectionView:
    """A new connection (the plan must include MonetX)."""
    await licensing.require_feature(_tenant(session), FEATURE)
    fields = _checked(
        {"enabled": True, "site_map": {}, **values},
        http_hosts=installation_allowance(settings).hosts,
    )
    await _check_kind_maps(session, values, fields)
    if "name" not in fields or "base_url" not in fields:
        missing = [f for f in ("name", "base_url") if f not in fields]
        raise ValidationFailed(errors=[_problem(f, "required") for f in missing])
    if await _name_taken(session, fields["name"], None):
        raise Conflict(code="monitoring_connection_name_taken")
    row = await ConnectionRepository(session).add(MonitoringConnection(**fields))
    secret = _check_token(token)
    if secret is not None:
        row.secret_ref = await integrations.store_connector_secret(
            session,
            settings,
            owner_kind=OWNER_KIND,
            owner_id=row.id,
            role=TOKEN_ROLE,
            secret_type=SecretType.API_TOKEN.value,
            value=secret,
        )
        await session.flush()
    await _event(session, row, "added")
    return ConnectionView.of(row)


async def update_connection(  # noqa: PLR0913 - the row, its changes, the token and the version
    session: AsyncSession,
    settings: Settings,
    connection_id: uuid.UUID,
    values: Mapping[str, Any],
    *,
    token: str | None,
    expected_version: int,
) -> ConnectionView:
    """Change a connection; a new token replaces the old one (rotated, same reference)."""
    await licensing.require_feature(_tenant(session), FEATURE)
    repository = ConnectionRepository(session)
    fields = _checked(
        values,
        await repository.get(connection_id),
        http_hosts=installation_allowance(settings).hosts,
    )
    await _check_kind_maps(session, values, fields)
    if "name" in fields and await _name_taken(session, fields["name"], connection_id):
        raise Conflict(code="monitoring_connection_name_taken")
    row = await repository.update(connection_id, expected_version=expected_version, changes=fields)
    secret = _check_token(token)
    if secret is not None:
        row.secret_ref = await integrations.store_connector_secret(
            session,
            settings,
            owner_kind=OWNER_KIND,
            owner_id=row.id,
            role=TOKEN_ROLE,
            secret_type=SecretType.API_TOKEN.value,
            value=secret,
        )
        await session.flush()
    await _event(session, row, "changed")
    return ConnectionView.of(row)


async def remove_connection(
    session: AsyncSession, connection_id: uuid.UUID, *, expected_version: int
) -> None:
    """Remove a connection; its token is forgotten. Its devices' CIs stay (never deleted)."""
    row = await ConnectionRepository(session).soft_delete(
        connection_id, expected_version=expected_version
    )
    await integrations.forget_connector_secrets(session, owner_kind=OWNER_KIND, owner_id=row.id)
    await _event(session, row, "removed")


async def list_unmapped_groups(
    session: AsyncSession, connection_id: uuid.UUID
) -> list[UnmappedGroup]:
    """MonetX groups this connection has seen that its site map doesn't map (INT-045 AC3(a)).

    From its devices' host groups (ended devices left out: MonetX no longer has them) and its
    problems' groups, each with how many devices and problems carry it; most seen first, at most
    200. The session's tenant only (RLS).
    """
    row = await ConnectionRepository(session).get(connection_id)
    if row.deleted_at is not None:
        raise NotFound(code="monitoring_connection_not_found")
    device_rows = await session.execute(
        select(MonitoredDevice.host_group, func.count())
        .where(
            MonitoredDevice.connection_id == connection_id,
            MonitoredDevice.host_group.is_not(None),
            MonitoredDevice.state != "ended",
        )
        .group_by(MonitoredDevice.host_group)
    )
    group = func.jsonb_array_elements_text(MonitoringProblem.groups).table_valued("value")
    problem_rows = await session.execute(
        select(group.c.value, func.count(func.distinct(MonitoringProblem.id)))
        .select_from(MonitoringProblem)
        .join(group, sa_true())
        .where(MonitoringProblem.connection_id == connection_id)
        .group_by(group.c.value)
    )
    return unmapped_groups(
        row.site_map or {},
        {str(name): int(count) for name, count in device_rows.all()},
        {str(name): int(count) for name, count in problem_rows.all()},
    )


async def _event(
    session: AsyncSession, row: MonitoringConnection, change: ConnectionChange
) -> None:
    await record_event(
        session,
        ConnectionChanged(connection_id=row.id, change=change, version=row.version),
        aggregate_id=row.id,
        aggregate_version=row.version,
    )


async def client_for(
    session: AsyncSession, settings: Settings, row: MonitoringConnection
) -> MonetXClient:
    """The connection's client, or `MonitoringUnavailableError(NO_SECRET)` without a token."""
    token = await integrations.read_connector_secret(
        session, settings, row.secret_ref, owner_kind=OWNER_KIND, owner_id=row.id
    )
    if token is None:
        raise MonitoringUnavailableError(NO_SECRET)
    return MonetXClient(_FACTORY[0](row, token, settings))


async def test_connection(
    session: AsyncSession, settings: Settings, connection_id: uuid.UUID
) -> str | None:
    """One read; None when it works, else the labelled reason (also kept on the connection)."""
    await licensing.require_feature(_tenant(session), FEATURE)
    row = await session.scalar(
        select(MonitoringConnection).where(
            MonitoringConnection.id == connection_id, MonitoringConnection.deleted_at.is_(None)
        )
    )
    if row is None:
        raise NotFound(code="monitoring_connection_not_found")
    try:
        await (await client_for(session, settings, row)).check()
    except MonitoringUnavailableError as error:
        row.last_error_code = error.code
        await session.flush()
        return error.code
    row.last_error_code = None
    await session.flush()
    return None
