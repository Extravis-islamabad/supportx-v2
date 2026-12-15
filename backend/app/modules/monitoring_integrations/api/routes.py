"""Monitoring integrations API (WP-053 S6): MonetX connections, topology runs and CI health.

Connections need `monitoring.manage`: create, change and remove carry RecentAuth (they hold the
API token), are audited and take Idempotency-Key / If-Match. The token goes in, never out: an
answer only says `has_secret`. Health needs `cmdb.view` and answers only for the CIs the reader
may see. Links to the same item in MonetX (REQ-INT-047) need `cmdb.view` too and answer only
for the CIs and work items the reader may see. Every route is rate-limited per user and per
tenant (`monitoring`).
"""

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.core.authorization import require_permission
from app.core.config import Settings
from app.core.database import TenantSession
from app.core.errors import ProblemDetail
from app.core.recent_auth import RecentAuth
from app.modules.audit import audited
from app.modules.identity_access import Subject
from app.modules.monitoring_integrations.domain.links import TEMPLATE_MAX
from app.modules.monitoring_integrations.domain.monitoring import (
    BUILT_IN_DEVICE_KINDS,
    HEALTH_IDS_MAX,
)
from app.modules.monitoring_integrations.infra.models import TopologyRun
from app.modules.monitoring_integrations.service import ci_problems as ci_problems_service
from app.modules.monitoring_integrations.service import connections as service
from app.modules.monitoring_integrations.service import health as health_service
from app.modules.monitoring_integrations.service import links as links_service
from app.modules.monitoring_integrations.service import topology
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.ratelimit import rate_limit

MANAGE = service.MANAGE
CMDB_VIEW = "cmdb.view"
LINK_IDS_MAX = HEALTH_IDS_MAX  # 200 CIs and 200 work items per request
Responses = dict[int | str, dict[str, object]]
RESPONSES: Responses = {
    401: {"model": ProblemDetail, "description": "Not signed in."},
    403: {"model": ProblemDetail, "description": "Missing permission, or MonetX not licensed."},
}
NOT_FOUND: Responses = {
    404: {"model": ProblemDetail, "description": "No such connection."},
}
CONFLICT: Responses = {409: {"model": ProblemDetail, "description": "Stale If-Match, or taken."}}

connections_router = APIRouter(
    prefix="/monitoring/connections",
    tags=["monitoring"],
    dependencies=[Depends(rate_limit("monitoring"))],
    responses=RESPONSES,
)
health_router = APIRouter(
    prefix="/monitoring/health",
    tags=["monitoring"],
    dependencies=[Depends(rate_limit("monitoring"))],
    responses=RESPONSES,
)
links_router = APIRouter(
    prefix="/monitoring/links",
    tags=["monitoring"],
    dependencies=[Depends(rate_limit("monitoring"))],
    responses=RESPONSES,
)
Manage = Annotated[Subject, Depends(require_permission(MANAGE))]
Viewer = Annotated[Subject, Depends(require_permission(CMDB_VIEW))]


def _app_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


AppSettings = Annotated[Settings, Depends(_app_settings)]


class MonitoringConnectionIn(BaseModel):
    """A MonetX connection. `token` is write-only: send it to set or replace it."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=service.NAME_MAX)
    base_url: str = Field(min_length=1, max_length=service.URL_MAX)
    token: str | None = Field(default=None, min_length=1, max_length=service.TOKEN_MAX)
    enabled: bool = True
    site_map: dict[str, uuid.UUID] = Field(
        default_factory=dict, description="MonetX group → SupportX site."
    )
    device_kinds: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "MonetX device kind (lowercase) → CI type API name; empty uses the built-in map "
            "(`built_in_device_kinds`). Applies from the next import only."
        ),
    )
    link_kinds: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "MonetX link kind (lowercase) → relationship type code; unmapped or missing is "
            "`connected_to`. Applies from the next import only."
        ),
    )
    problem_url_template: str | None = Field(
        default=None,
        max_length=TEMPLATE_MAX,
        description=(
            "Link to a problem in MonetX, with `{problem_id}`: an http(s) address on the "
            "connection's own host and port. Empty or null shows no link (REQ-INT-047)."
        ),
    )
    device_url_template: str | None = Field(
        default=None,
        max_length=TEMPLATE_MAX,
        description=(
            "Link to a device in MonetX, with `{host_id}`: an http(s) address on the "
            "connection's own host and port. Empty or null shows no link (REQ-INT-047)."
        ),
    )

    def values(self) -> dict[str, Any]:
        """The stored fields (never the token)."""
        return {
            "name": self.name,
            "base_url": self.base_url,
            "enabled": self.enabled,
            "site_map": {k: str(v) for k, v in self.site_map.items()},
            "problem_url_template": self.problem_url_template,
            "device_url_template": self.device_url_template,
        } | {
            # Only when sent: a form that doesn't show the maps never clears them on save.
            field: dict(getattr(self, field))
            for field in ("device_kinds", "link_kinds")
            if field in self.model_fields_set
        }


class MonitoringConnectionOut(BaseModel):
    """A connection: never its token, only whether one is set."""

    id: uuid.UUID
    name: str
    base_url: str
    enabled: bool
    has_secret: bool
    has_webhook_secret: bool = Field(description="Whether a problem webhook secret is set.")
    webhook_url: str = Field(
        description="Where MonetX posts problems (S7a). Not a secret; the signing secret is."
    )
    site_map: dict[str, str]
    device_kinds: dict[str, str] = Field(description="The admin's device kind map (overrides).")
    link_kinds: dict[str, str] = Field(description="The admin's link kind map (overrides).")
    built_in_device_kinds: dict[str, str] = Field(
        description="The built-in device kind map an empty admin map means (others: hardware)."
    )
    last_run_at: datetime | None
    last_error_code: str | None
    problem_url_template: str | None = Field(description="Link to a problem; null: no link.")
    device_url_template: str | None = Field(description="Link to a device; null: no link.")
    version: int

    @classmethod
    def of(cls, view: service.ConnectionView, settings: Settings) -> "MonitoringConnectionOut":
        """From the service's view, with the webhook's address."""
        fields = {k: v for k, v in view.__dict__.items() if k != "tenant_id"}
        return cls(
            **fields,
            webhook_url=service.webhook_url(settings, view.tenant_id, view.id),
            built_in_device_kinds=dict(BUILT_IN_DEVICE_KINDS),
        )


class MonitoringConnectionTestOut(BaseModel):
    """A connection test: ok, or a labelled reason code."""

    ok: bool
    reason: str | None = None


class TopologyRunOut(BaseModel):
    """One topology import."""

    id: uuid.UUID
    state: str
    started_at: datetime
    finished_at: datetime | None
    counts: dict[str, int]
    error_code: str | None

    @classmethod
    def of(cls, run: TopologyRun) -> "TopologyRunOut":
        """From a run row."""
        return cls(
            id=run.id,
            state=run.state,
            started_at=run.started_at,
            finished_at=run.finished_at,
            counts={str(k): int(v) for k, v in (run.counts or {}).items()},
            error_code=run.error_code,
        )


class UnmappedGroupOut(BaseModel):
    """A MonetX group the connection has seen with no site in its map (REQ-INT-045)."""

    name: str = Field(description="The MonetX group's name, as MonetX sends it.")
    devices: int = Field(description="Devices of this connection in the group (not ended).")
    problems: int = Field(description="Problems of this connection that name the group.")


class CiHealthOut(BaseModel):
    """One CI's health: a state code, since when, how many problems, and why if unknown."""

    ci_id: uuid.UUID
    state: str
    since: datetime | None
    problem_count: int
    reason: str | None
    not_seen_since: datetime | None = Field(
        default=None,
        description="While MonetX's last import missed this CI's device: when it was last seen.",
    )
    seen_again_since: datetime | None = Field(
        default=None,
        description="MonetX reports the device again but its CI stays ended: since when (0252).",
    )


class CiHealthList(BaseModel):
    """Health of the CIs asked for that the reader may see (others are absent)."""

    items: list[CiHealthOut]


class MonetxLinksOut(BaseModel):
    """Links to the same item in MonetX, by ID; an item without one is absent (no dead link)."""

    cis: dict[uuid.UUID, str] = Field(description="CI → its device in MonetX.")
    work_items: dict[uuid.UUID, str] = Field(description="Work item → its problem in MonetX.")


@connections_router.get("", summary="List MonetX connections")
async def list_connections(
    session: TenantSession, subject: Manage, settings: AppSettings
) -> list[MonitoringConnectionOut]:
    """Every connection of the tenant."""
    del subject
    return [
        MonitoringConnectionOut.of(v, settings) for v in await service.list_connections(session)
    ]


@connections_router.post(
    "",
    summary="Add a MonetX connection",
    status_code=status.HTTP_201_CREATED,
    response_model=MonitoringConnectionOut,
    responses=CONFLICT,
    dependencies=[
        RecentAuth,
        audited("monitoring.connection_created", object_type="monitoring_connection"),
    ],
)
async def create_connection(
    body: MonitoringConnectionIn,
    session: TenantSession,
    subject: Manage,
    idempotency: Idempotency,
    settings: AppSettings,
) -> Response:
    """Send an Idempotency-Key: a retried request returns the same 201."""
    del subject

    async def run() -> Created:
        view = await service.create_connection(session, settings, body.values(), token=body.token)
        out = MonitoringConnectionOut.of(view, settings)
        return Created(body=out, headers={"ETag": f'"{out.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@connections_router.get("/{connection_id}", summary="Get a MonetX connection", responses=NOT_FOUND)
async def get_connection(
    connection_id: uuid.UUID,
    session: TenantSession,
    subject: Manage,
    response: Response,
    settings: AppSettings,
) -> MonitoringConnectionOut:
    """One connection, with its version as ETag."""
    del subject
    out = MonitoringConnectionOut.of(await service.get_connection(session, connection_id), settings)
    set_etag(response, out.version)
    return out


@connections_router.put(
    "/{connection_id}",
    summary="Change a MonetX connection",
    responses={**NOT_FOUND, **CONFLICT},
    dependencies=[
        RecentAuth,
        audited(
            "monitoring.connection_changed",
            object_type="monitoring_connection",
            object_param="connection_id",
        ),
    ],
)
async def update_connection(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    connection_id: uuid.UUID,
    body: MonitoringConnectionIn,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    response: Response,
    settings: AppSettings,
) -> MonitoringConnectionOut:
    """If-Match: the version you read. Leave `token` out to keep the current one."""
    del subject
    view = await service.update_connection(
        session,
        settings,
        connection_id,
        body.values(),
        token=body.token,
        expected_version=version,
    )
    out = MonitoringConnectionOut.of(view, settings)
    set_etag(response, out.version)
    return out


@connections_router.delete(
    "/{connection_id}",
    summary="Remove a MonetX connection",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={**NOT_FOUND, **CONFLICT},
    dependencies=[
        RecentAuth,
        audited(
            "monitoring.connection_removed",
            object_type="monitoring_connection",
            object_param="connection_id",
        ),
    ],
)
async def remove_connection(
    connection_id: uuid.UUID, session: TenantSession, subject: Manage, version: ExpectedVersion
) -> Response:
    """Stop reading this MonetX. Its CIs stay; its token is forgotten."""
    del subject
    await service.remove_connection(session, connection_id, expected_version=version)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@connections_router.get(
    "/{connection_id}/test", summary="Test a MonetX connection", responses=NOT_FOUND
)
async def test_connection(
    connection_id: uuid.UUID, session: TenantSession, subject: Manage, settings: AppSettings
) -> MonitoringConnectionTestOut:
    """One read of MonetX (GET only). A failure is a labelled reason, never MonetX's text."""
    del subject
    reason = await service.test_connection(session, settings, connection_id)
    return MonitoringConnectionTestOut(ok=reason is None, reason=reason)


@connections_router.get(
    "/{connection_id}/runs", summary="List topology imports", responses=NOT_FOUND
)
async def list_runs(
    connection_id: uuid.UUID, session: TenantSession, subject: Manage
) -> list[TopologyRunOut]:
    """The connection's latest imports, newest first."""
    del subject
    await service.get_connection(session, connection_id)  # 404 when gone
    return [TopologyRunOut.of(r) for r in await topology.list_runs(session, connection_id)]


@connections_router.post(
    "/{connection_id}/runs",
    summary="Import the topology now",
    status_code=status.HTTP_202_ACCEPTED,
    responses=NOT_FOUND,
    dependencies=[
        audited(
            "monitoring.topology_requested",
            object_type="monitoring_connection",
            object_param="connection_id",
        )
    ],
)
async def request_run(
    connection_id: uuid.UUID, session: TenantSession, subject: Manage
) -> TopologyRunOut:
    """Starts within a minute; a run already waiting is returned instead of a second one."""
    del subject
    return TopologyRunOut.of(await topology.request_run(session, connection_id))


@connections_router.get(
    "/{connection_id}/unmapped-groups",
    summary="MonetX groups with no SupportX site",
    responses=NOT_FOUND,
)
async def list_unmapped_groups(
    connection_id: uuid.UUID, session: TenantSession, subject: Manage
) -> list[UnmappedGroupOut]:
    """Groups seen on the connection's devices and problems that its site map leaves out.

    Most seen first, at most 200. Map one by changing the connection's `site_map` (If-Match).
    """
    del subject
    return [
        UnmappedGroupOut(name=g.name, devices=g.devices, problems=g.problems)
        for g in await service.list_unmapped_groups(session, connection_id)
    ]


class CiProblemOut(BaseModel):
    """One open MonetX problem of a CI. `title` is MonetX's own text: show it as plain text."""

    external_id: str
    severity: str = Field(description="critical, major, minor or warning (monitoring_severity).")
    state: str = Field(description="open or updated (monitoring_problem_state).")
    opened_at: datetime | None
    title: str | None = Field(description="Read live, never stored; null when unavailable.")


class CiProblemsOut(BaseModel):
    """A CI's open MonetX problems (REQ-CMDB-012), newest first."""

    items: list[CiProblemOut]
    titles_unavailable: bool = Field(
        description="MonetX couldn't be read now: the problems show without their titles."
    )


@health_router.get("/problems", summary="Open MonetX problems of a CI")
async def get_ci_problems(
    session: TenantSession, subject: Viewer, settings: AppSettings, ci_id: uuid.UUID
) -> CiProblemsOut:
    """Read-only. A CI you may not see is 404; MonetX unreachable is never an error."""
    found = await ci_problems_service.ci_problems(session, subject, settings, ci_id)
    return CiProblemsOut(
        items=[
            CiProblemOut(
                external_id=p.external_id,
                severity=p.severity,
                state=p.state,
                opened_at=p.opened_at,
                title=p.title,
            )
            for p in found.items
        ],
        titles_unavailable=found.titles_unavailable,
    )


@health_router.get("", summary="Health of CIs from MonetX")
async def get_health(
    session: TenantSession,
    subject: Viewer,
    settings: AppSettings,
    ci_ids: Annotated[list[uuid.UUID], Query(min_length=1, max_length=HEALTH_IDS_MAX)],
) -> CiHealthList:
    """Up to 200 CIs. A CI you may not see is absent; one MonetX doesn't watch is `unmonitored`."""
    found = await health_service.health_for(session, subject, settings, ci_ids)
    unseen = await health_service.not_seen_since(session, list(found))
    again = await health_service.seen_again_since(session, list(found))
    return CiHealthList(
        items=[
            CiHealthOut(
                ci_id=ci_id,
                state=h.state.value,
                since=h.since,
                problem_count=h.problem_count,
                reason=h.reason,
                not_seen_since=unseen.get(ci_id),
                seen_again_since=again.get(ci_id),
            )
            for ci_id, h in found.items()
        ]
    )


@links_router.get("", summary="Links to the same items in MonetX")
async def get_links(
    session: TenantSession,
    subject: Viewer,
    ci_ids: Annotated[list[uuid.UUID] | None, Query(max_length=LINK_IDS_MAX)] = None,
    work_item_ids: Annotated[list[uuid.UUID] | None, Query(max_length=LINK_IDS_MAX)] = None,
) -> MonetxLinksOut:
    """Up to 200 of each. A CI or work item you may not see, or with no link set, is absent."""
    found = await links_service.links_for(
        session, subject, ci_ids=ci_ids or [], work_item_ids=work_item_ids or []
    )
    return MonetxLinksOut(cis=found.cis, work_items=found.work_items)


# The links router is last: the module's `router_features` lists one entry per router in order.
ROUTERS = (connections_router, health_router, links_router)
