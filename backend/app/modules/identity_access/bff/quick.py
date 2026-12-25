"""Dev-only quick sign-in for the demo tenants' personas (D-151, D-242). Not the product API.

`/api/v1/auth/dev/...` answers 404, as if it did not exist, unless all of these hold:
- `SUPPORTX_DEV_QUICK_SIGN_IN` is on, which only the local dev profile allows (app/core/config.py)
  and the Helm chart refuses to render (templates/_guards.tpl);
- the request comes from a loopback address with a localhost Host header (or a demo tenant's
  own `showcase.localhost` / `bank.localhost`, F5 and D-242), and nothing forwarded from
  elsewhere;
- the host's tenant (a fixed allow-list: localhost and showcase.localhost are the showcase's,
  bank.localhost the bank's) has its own persona password and TOTP key set, and exists;
- D-245: that tenant is on the configured QA list (`SUPPORTX_QA_TENANT_IDS`, by ID) and its own
  audited switch is on (off by default). So a tenant switched off shows no persona button.
A host offers and signs in only its own tenant's personas: another tenant's persona is a 404.
A sign-in goes through Keycloak and the normal session path (AuthService.quick_sign_in) and is
audited (`session.quick_sign_in`: who, which persona, the client address). Hidden from OpenAPI.
"""

import uuid
from dataclasses import dataclass
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from app.core.authorization import public_route
from app.core.config import Settings
from app.core.database import Database
from app.core.entitlements import entitlement_exempt
from app.core.errors import NotFound, ServiceUnavailable
from app.core.logging import get_logger
from app.core.tenancy import TenantContext
from app.modules.audit import RequestFacts, record_alone
from app.modules.identity_access.bff.cookies import set_session_cookie
from app.modules.identity_access.bff.routes import Auth
from app.modules.identity_access.domain import quick_sign_in as quick
from app.modules.identity_access.service import quick_sign_in_settings as quick_settings
from app.modules.identity_access.service.auth import quick_sign_in_secrets
from app.modules.organization import tenant_for_slug

router = APIRouter(prefix="/auth/dev", tags=["dev"], include_in_schema=False)
log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class QuickTenant:
    """The demo tenant this request's host offers personas for (D-242)."""

    slug: str
    tenant_id: uuid.UUID


async def _tenant(request: Request, auth: Auth) -> QuickTenant:
    """The host's demo tenant, when the dev-only setting is on and the request is local; else 404.

    One gate for every tenant host (D-242): the same `is_local` check, then the fixed host →
    tenant allow-list, then that tenant's own secrets (absent: not offered, never another's).
    """
    settings = auth.settings

    def present(names: tuple[str, ...]) -> list[str]:
        return [value for name in names if (value := request.headers.get(name)) is not None]

    client = request.client.host if request.client else None
    host = request.headers.get("host")
    forwarded_hosts = present(quick.FORWARDED_HOST_HEADERS)
    if not settings.dev_quick_sign_in or not quick.is_local(
        client, host, present(quick.FORWARDED_ADDRESS_HEADERS), forwarded_hosts
    ):
        raise NotFound
    slug = quick.tenant_for_host(host, forwarded_hosts)
    if slug is None or quick_sign_in_secrets(settings, slug) is None:
        raise NotFound
    database = getattr(request.app.state, "db", None)
    found = None if database is None else await tenant_for_slug(database, slug)
    if found is None or database is None:
        raise NotFound
    # D-245: only a tenant on the QA list whose own switch is on; else the page shows nothing.
    if not await switched_on(database, settings, found.tenant_id):
        raise NotFound
    return QuickTenant(slug, found.tenant_id)


async def switched_on(database: Database, settings: Settings, tenant_id: uuid.UUID) -> bool:
    """On the QA list and the tenant's own switch on (D-245), read in that tenant's session."""
    async with database.tenant_session(TenantContext(tenant_id)) as session:
        return await quick_settings.enabled_for(session, settings, tenant_id)


Tenant = Annotated[QuickTenant, Depends(_tenant)]


class PersonaOut(BaseModel):
    """A button on the dev sign-in page (names come from labels: dev_persona.<code>)."""

    code: str
    email: str
    app: Literal["console", "portal"]
    enrolled: bool = Field(description="False: signs in the normal way and sets up two-step.")


class QuickSignInIn(BaseModel):
    """Which persona."""

    persona: str = Field(max_length=40)


class QuickSignInOut(BaseModel):
    """Where to go, signed in; or, for the new starter, where their set-up link went."""

    redirect_to: str | None = None
    setup_link_sent_to: str | None = Field(
        default=None,
        description="The new starter: Keycloak e-mailed this address a two-step set-up link.",
    )


# How long the new starter's set-up link works (Keycloak's action token lifespan).
SETUP_LINK_SECONDS = 15 * 60


@router.get("/personas")
@entitlement_exempt
@public_route
async def personas(tenant: Tenant) -> list[PersonaOut]:
    """The host's own tenant's personas only (dev only; D-242: never another tenant's)."""
    return [
        PersonaOut(code=p.code, email=p.email, app=p.app, enrolled=p.enrolled)
        for p in quick.personas_for(tenant.slug)
    ]


async def _send_setup_link(
    request: Request, who: quick.Persona, tenant_id: uuid.UUID, database: Database
) -> QuickSignInOut:
    """The new starter: Keycloak's own e-mail with a link to the two-step set-up (QA10).

    QA never types a password, and Keycloak shows its set-up pages only after one, so its
    action link (sent to the local mail catcher) opens them without it. Keycloak's real pages,
    Keycloak's real token; nothing here signs anyone in. Audited like every quick sign-in.
    """
    admin = getattr(request.app.state, "identity_admin", None)
    if admin is None:
        raise ServiceUnavailable(code="identity_admin_not_configured")
    found = await admin.find_user(who.email)
    if found is None:
        raise NotFound  # not seeded yet: make showcase-seed
    # The entry first (lane C): a failed audit never leaves a link sent without one.
    await record_alone(
        database,
        TenantContext(tenant_id),
        action_code="session.quick_sign_in",
        facts=RequestFacts.of(request, client=who.app),
        object_type="user",
        object_id=found.id,
        details={"persona": who.code, "setup_link": True},
    )
    await admin.send_actions_email(found.id, ["CONFIGURE_TOTP"], SETUP_LINK_SECONDS)
    return QuickSignInOut(setup_link_sent_to=who.email)


@router.post("/sign-in")
@entitlement_exempt
@public_route
async def sign_in(
    body: QuickSignInIn, request: Request, response: Response, auth: Auth, tenant: Tenant
) -> QuickSignInOut:
    """Sign a persona in (dev only); the new starter is mailed Keycloak's set-up link instead."""
    # Another site open in the same browser could post here too (sign-in CSRF against
    # localhost): only the page on this local address may.
    origin = request.headers.get("origin")
    if origin is None or urlsplit(origin).netloc != request.headers.get("host"):
        raise NotFound
    who = quick.persona(body.persona)
    # D-242: a persona signs in only on its own tenant's host, as if unknown elsewhere.
    if who is None or who.tenant != tenant.slug:
        raise NotFound
    tenant_id = tenant.tenant_id
    database = getattr(request.app.state, "db", None)
    if database is None:  # no audit without a database: never a session either
        raise ServiceUnavailable(code="database_not_configured")
    if not who.enrolled:
        return await _send_setup_link(request, who, tenant_id, database)
    result = await auth.quick_sign_in(
        who, tenant_id, quick.app_origin_on(auth.origin(who.app), request.headers.get("host"))
    )
    try:
        await record_alone(
            database,
            TenantContext(tenant_id, uuid.UUID(result.session.user_id)),
            action_code="session.quick_sign_in",
            facts=RequestFacts.of(request, client=who.app),
            object_type="user",
            object_id=result.session.user_id,
            details={"persona": who.code},
        )
    except Exception as exc:
        # Every quick sign-in is audited (D-151): without its entry, no session (nor Keycloak's).
        log.exception("quick_sign_in_audit_failed", persona=who.code)
        await auth.logout(result.session_id, result.session)
        raise ServiceUnavailable from exc
    set_session_cookie(response, auth.settings, result.session_id)
    return QuickSignInOut(redirect_to=result.redirect_to)
