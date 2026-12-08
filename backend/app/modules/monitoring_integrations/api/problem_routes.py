"""MonetX problems into incidents (WP-053 S7a): the signed webhook, policies, the webhook secret.

- `POST /monitoring/webhooks/{tenant_id}/{connection_id}`: **public** (no session; the
  signature is the credential). The tenant comes only from the URL: its session is opened
  directly and the connection is looked up under ordinary RLS (the coordinator's #660 ruling, no
  cross-tenant lookup). The URL isn't a secret; the signing secret is. At most 64 KB;
  rate-limited per source address and per (tenant, connection) path. Every unverified delivery
  (a malformed ID, an unknown or unlicensed tenant, an unknown, disabled or other tenant's
  connection, no secret, a bad signature, an old timestamp) gets the **same** 401
  `monitoring_webhook_refused`, with the HMAC computed every time. The answer says nothing about
  what was wrong; the timing is not fully uniform (a known connection costs a query and a
  decrypt), which matters little as the IDs are in the URL, not secrets.
- `/monitoring/connections/{id}/policy` (GET, POST, PUT, DELETE): `monitoring.manage`, audited,
  Idempotency-Key on create and If-Match on change. The rules are D-194's basic scope only (two
  mappings, the template, recovery); simulate and screening rules aren't in the API.
- `POST /monitoring/connections/{id}/webhook-secret`: a new secret, shown once (RecentAuth,
  audited, If-Match).
"""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.core.authorization import public_route, require_permission
from app.core.config import Settings
from app.core.database import Database, TenantSession, get_database
from app.core.entitlements import entitlement_exempt
from app.core.errors import BadRequest, ProblemDetail, RateLimited, Unauthenticated
from app.core.recent_auth import RecentAuth
from app.modules.audit import audited
from app.modules.identity_access import Subject
from app.modules.monitoring_integrations.service import policies as service
from app.modules.monitoring_integrations.service import problems
from app.modules.monitoring_integrations.service.connections import MANAGE
from app.shared.api.concurrency import ExpectedVersion, set_etag
from app.shared.api.idempotency import Created, Idempotency
from app.shared.api.ratelimit import RATE_LIMITER_STATE, RateLimiter, ip_rate_limit, rate_limit

PER_ADDRESS = 120  # deliveries a minute from one address (a flood guard; the signature protects)
PER_CONNECTION = 300  # deliveries a minute for one connection (a busy MonetX, with room)
Manage = Annotated[Subject, Depends(require_permission(MANAGE))]
DatabaseDep = Annotated[Database, Depends(get_database)]
Responses = dict[int | str, dict[str, object]]
RESPONSES: Responses = {
    401: {"model": ProblemDetail, "description": "Not signed in."},
    403: {"model": ProblemDetail, "description": "Missing permission, or MonetX not licensed."},
    404: {"model": ProblemDetail, "description": "No such connection or policy."},
}

webhook_router = APIRouter(
    prefix="/monitoring/webhooks",
    tags=["monitoring"],
    dependencies=[Depends(ip_rate_limit("monitoring_webhook_address", PER_ADDRESS))],
)
policy_router = APIRouter(
    prefix="/monitoring/connections",
    tags=["monitoring"],
    dependencies=[Depends(rate_limit("monitoring"))],
    responses=RESPONSES,
)


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


AppSettings = Annotated[Settings, Depends(_settings)]


async def _body(request: Request) -> bytes:
    """The raw body, read no further than the cap (a bigger one is refused as unverified)."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > problems.BODY_MAX:
        raise Unauthenticated(code=problems.REFUSED)
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > problems.BODY_MAX:
            raise Unauthenticated(code=problems.REFUSED)
        chunks.append(chunk)
    return b"".join(chunks)


async def _per_connection(request: Request, tenant_id: str, connection_id: str) -> None:
    """Count the delivery against its raw path (before anything is parsed or looked up)."""
    limiter: RateLimiter | None = getattr(request.app.state, RATE_LIMITER_STATE, None)
    if limiter is None:
        return
    try:
        decision = await limiter.hit_address(
            "monitoring_webhook_connection",
            f"connection:{tenant_id[:64]}/{connection_id[:64]}",
            PER_CONNECTION,
            60,
        )
    except Exception:  # noqa: BLE001 - fail open like the other limits: the signature protects
        return
    if not decision.allowed:
        raise RateLimited(code="rate_limited")


class WebhookAccepted(BaseModel):
    """How many problems the delivery carried (0: a repeat)."""

    received: int


@webhook_router.post(
    "/{tenant_id}/{connection_id}",
    summary="MonetX posts problems here (signed; no sign-in)",
    responses={
        401: {"model": ProblemDetail, "description": "Not verified (always the same answer)."},
        400: {"model": ProblemDetail, "description": "Verified, but not a problem list."},
        429: {"model": ProblemDetail, "description": "Too many deliveries."},
        503: {"model": ProblemDetail, "description": "Incidents can't be made yet."},
    },
)
@entitlement_exempt  # no tenant before the signature is checked; the licence is checked inside
@public_route  # no session on purpose: the connection's signing secret is the credential
async def receive_problems(
    tenant_id: str,
    connection_id: str,
    request: Request,
    database: DatabaseDep,
    settings: AppSettings,
) -> WebhookAccepted:
    """Send `X-SupportX-Timestamp`, `X-SupportX-Signature` and a unique `X-MonetX-Delivery`.

    Both path segments are read as text and parsed in the service, so a malformed one gets the
    same 401 as any other refusal (never a 422 that says which part was wrong).
    """
    await _per_connection(request, tenant_id, connection_id)
    body = await _body(request)
    try:
        received = await problems.receive(
            database, settings, tenant_id, connection_id, dict(request.headers), body
        )
    except problems.WebhookRefused:
        raise Unauthenticated(code=problems.REFUSED) from None
    except problems.WebhookInvalid as invalid:
        raise BadRequest(code=invalid.code) from None
    return WebhookAccepted(received=received)


SeverityCode = Literal["critical", "major", "minor", "warning"]
PriorityCode = Literal["p1", "p2", "p3", "p4"]


class PolicyRules(BaseModel):
    """D-194's basic scope: how every problem becomes an incident (codes and IDs only)."""

    model_config = ConfigDict(extra="forbid")

    priorities: dict[SeverityCode, PriorityCode] = Field(
        default_factory=dict,
        description="MonetX severity → incident priority; a severity left out takes the default "
        "(critical p1, major p2, minor p3, warning p4).",
    )
    group_map: dict[Annotated[str, Field(min_length=1, max_length=200)], uuid.UUID] = Field(
        default_factory=dict,
        max_length=200,
        description="MonetX host group → support group (live groups of this tenant only).",
    )
    fallback_group_id: uuid.UUID | None = Field(
        default=None, description="The support group when no host group is mapped."
    )
    template_id: uuid.UUID | None = Field(
        default=None, description="The incident template (required to enable the policy)."
    )
    resolve_on_recovery: bool = Field(
        default=True,
        description="On recovery, resolve the incident if no person has worked on it (D-194); "
        "a worked incident stays open with a note and its assignee is told.",
    )


class PolicyIn(BaseModel):
    """A connection's problem policy."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=service.NAME_MAX)
    rules: PolicyRules = Field(default_factory=PolicyRules)
    enabled: bool = False
    service_account_id: uuid.UUID | None = None
    default_requester_id: uuid.UUID | None = None
    default_site_id: uuid.UUID | None = Field(
        default=None,
        description="The incident's site when none of the problem's MonetX groups maps to one "
        "through the connection's site map (a live site of this tenant; REQ-INT-045).",
    )


class PolicyOut(BaseModel):
    """A connection's problem policy."""

    id: uuid.UUID
    connection_id: uuid.UUID
    name: str
    rules: PolicyRules
    enabled: bool
    service_account_id: uuid.UUID | None
    default_requester_id: uuid.UUID | None
    default_site_id: uuid.UUID | None
    version: int

    @classmethod
    def of(cls, view: service.PolicyView) -> "PolicyOut":
        """From the service's view."""
        values = dict(view.__dict__)
        values["rules"] = PolicyRules.model_validate(
            {k: v for k, v in (view.rules or {}).items() if k in PolicyRules.model_fields}
        )
        return cls(**values)


class WebhookSecretOut(BaseModel):
    """The new secret: shown this once. The previous one works until `previous_valid_until`."""

    secret: str
    previous_valid_until: str | None


@policy_router.get("/{connection_id}/policy", summary="A connection's problem policy")
async def get_policy(
    connection_id: uuid.UUID, session: TenantSession, subject: Manage, response: Response
) -> PolicyOut | None:
    """The policy, with its version as ETag; null when there is none."""
    del subject
    view = await service.get_policy(session, connection_id)
    if view is None:
        return None
    set_etag(response, view.version)
    return PolicyOut.of(view)


@policy_router.post(
    "/{connection_id}/policy",
    summary="Add a connection's problem policy",
    status_code=status.HTTP_201_CREATED,
    response_model=PolicyOut,
    dependencies=[
        audited(
            "monitoring.policy_created",
            object_type="monitoring_connection",
            object_param="connection_id",
        )
    ],
)
async def create_policy(
    connection_id: uuid.UUID,
    body: PolicyIn,
    session: TenantSession,
    subject: Manage,
    idempotency: Idempotency,
) -> Response:
    """Send an Idempotency-Key. Enabling needs a template and a service account with its rights."""
    del subject

    async def run() -> Created:
        view = await service.save_policy(
            session, connection_id, body.model_dump(mode="json"), expected_version=None
        )
        out = PolicyOut.of(view)
        return Created(body=out, headers={"ETag": f'"{out.version}"'})

    return await idempotency.run(body, run, status_code=status.HTTP_201_CREATED)


@policy_router.put(
    "/{connection_id}/policy",
    summary="Change a connection's problem policy",
    dependencies=[
        audited(
            "monitoring.policy_changed",
            object_type="monitoring_connection",
            object_param="connection_id",
        )
    ],
)
async def update_policy(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    connection_id: uuid.UUID,
    body: PolicyIn,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    response: Response,
) -> PolicyOut:
    """If-Match: the version you read."""
    del subject
    view = await service.save_policy(
        session, connection_id, body.model_dump(mode="json"), expected_version=version
    )
    set_etag(response, view.version)
    return PolicyOut.of(view)


@policy_router.delete(
    "/{connection_id}/policy",
    summary="Remove a connection's problem policy",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[
        audited(
            "monitoring.policy_removed",
            object_type="monitoring_connection",
            object_param="connection_id",
        )
    ],
)
async def remove_policy(
    connection_id: uuid.UUID, session: TenantSession, subject: Manage, version: ExpectedVersion
) -> Response:
    """Stop making incidents from this connection's problems."""
    del subject
    await service.remove_policy(session, connection_id, expected_version=version)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@policy_router.post(
    "/{connection_id}/webhook-secret",
    summary="A new webhook signing secret (shown once)",
    dependencies=[
        RecentAuth,
        audited(
            "monitoring.webhook_secret_rotated",
            object_type="monitoring_connection",
            object_param="connection_id",
        ),
    ],
)
async def rotate_webhook_secret(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    connection_id: uuid.UUID,
    session: TenantSession,
    subject: Manage,
    version: ExpectedVersion,
    settings: AppSettings,
    response: Response,
) -> WebhookSecretOut:
    """If-Match: the connection's version. The previous secret works for one more day."""
    del subject
    made = await service.rotate_webhook_secret(
        session, settings, connection_id, expected_version=version
    )
    response.headers["Cache-Control"] = "no-store"
    set_etag(response, made.version)
    return WebhookSecretOut(
        secret=made.secret,
        previous_valid_until=(
            made.previous_valid_until.isoformat() if made.previous_valid_until else None
        ),
    )


ROUTERS = (policy_router, webhook_router)
