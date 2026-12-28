"""Identity and access module (architecture.md §6.1, §11.1).

BFF login with Keycloak, sessions and users. The BFF lives in `bff/` inside the Core API (D-009).

Also the authorization policy layer (WP-016, architecture.md §11.2): permission catalogue, roles,
assignments and the one policy service the API, search, realtime and AI agents use.

Public interface for other modules: `UserType`, `Subject`, `ResourceType`, `authorize`,
`authorize_stored`, `unrestricted`, `scope_filter`, `visible`, `require`, `user_names`,
`user_contacts`,
`register_duties` with `DutyLookup` and `OpenDuty` (REQ-REL-024 AC2: a module's open duties for
the role editor's preview), `cost_rate` (a person's cost per hour at a moment, for worklog cost
snapshots; no permission check inside, the caller gates who sees money), and
`get_policy` (FastAPI dependency giving the policy service, e.g. who holds a permission, for
owner pickers); GDPR erasure (ADR-052): `PersonData`, `ErasureBatch`, `ERASE_BATCH` and
`register_person_data` (each module that holds person data registers its port; `REQUIRED_PORTS`
lists those the job will not run without), the mentions report (S1b): `PersonMentions`,
`Mention`, `MentionBatch`, `MentionTerms`, `MentionMatchKind`, `MENTION_BATCH`,
`register_mentions`, `REQUIRED_MENTION_PORTS`, and the matching helpers `count_matches` and
`redact_matches` (plain text) and `count_matches_html` and `redact_html` (rich text: between tags
only), `ERASED_ON_REQUEST` (D2a: the one marker for blanked
requester text, from app.shared.erasure), and `legal_hold` / `person_held` (H1: a held person is
never erased). Sessions reach the rest of the app only as the `TenantContext` resolved by
app.core.tenancy; routes declare permissions with app.core.authorization.require_permission.
"""

import functools
import uuid
from dataclasses import dataclass

import httpx
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.authorization import (
    AUTHORIZER_STATE,
    register_access_invalidator,
    unregister_access_invalidator,
)
from app.core.config import Settings
from app.core.logging import get_logger
from app.core.modules import ModuleRegistry, ModuleSpec, discover_modules
from app.core.tenancy import ANY_SOURCE, NO_SIGN_IN, SESSION_RESOLVER_STATE, AccessSource
from app.core.valkey import client as valkey_client
from app.modules.identity_access.api.access import get_policy
from app.modules.identity_access.api.access import router as access_router
from app.modules.identity_access.api.account import router as account_router
from app.modules.identity_access.api.api_keys import router as api_keys_router
from app.modules.identity_access.api.cost_rates import router as cost_rates_router
from app.modules.identity_access.api.erasure import erasures_router
from app.modules.identity_access.api.erasure import people_router as privacy_router
from app.modules.identity_access.api.field_access import router as field_access_router
from app.modules.identity_access.api.group_mappings import router as group_mappings_router
from app.modules.identity_access.api.identity import router as identity_router
from app.modules.identity_access.api.invite_links import public_router as invite_links_router
from app.modules.identity_access.api.my_access import router as my_access_router
from app.modules.identity_access.api.people import access_router as access_settings_router
from app.modules.identity_access.api.people import imports_router, people_router
from app.modules.identity_access.api.previews import router as previews_router
from app.modules.identity_access.api.resource_access import router as resource_access_router
from app.modules.identity_access.api.routes import router as users_router
from app.modules.identity_access.api.security_overview import router as security_overview_router
from app.modules.identity_access.api.service_accounts import router as service_accounts_router
from app.modules.identity_access.api.service_roles import (
    ServiceRoleOut,
    ServiceRolesOut,
    service_roles_out,
)
from app.modules.identity_access.api.support_grants import public_router as support_public_router
from app.modules.identity_access.api.support_grants import router as support_grants_router
from app.modules.identity_access.api.verified_domains import router as verified_domains_router
from app.modules.identity_access.bff.cookies import cookie_name
from app.modules.identity_access.bff.quick import router as quick_router
from app.modules.identity_access.bff.realtime import router as realtime_router
from app.modules.identity_access.bff.routes import router
from app.modules.identity_access.domain.group_mappings import SourceKind as GroupSourceKind
from app.modules.identity_access.domain.identity import NOT_PEOPLE, UserType
from app.modules.identity_access.domain.mentions import (
    MentionMatchKind,
    MentionTerms,
    count_matches,
    count_matches_html,
    redact_html,
)
from app.modules.identity_access.domain.mentions import redact as redact_matches
from app.modules.identity_access.domain.permissions import (
    ASSET_MANAGER,
    CHANGE_MANAGER,
    DEPARTMENT_VIEWER,
    IDENTITY_PERMISSIONS,
    KNOWLEDGE_MANAGER,
    PROBLEM_MANAGER,
    PURCHASE_MANAGER,
    RELEASE_MANAGER,
    REPORT_VIEWER,
    RESERVED_PERMISSIONS,
    SERVICE_DESK_MANAGER,
    SITE_ADMIN,
    TEAM_LEAD,
    Catalogue,
)
from app.modules.identity_access.domain.policy import (
    AccessRule,
    RecordFacts,
    RuleExplained,
    Subject,
    explain_rule,
    may_preview,
)
from app.modules.identity_access.events import EVENTS
from app.modules.identity_access.infra.crypto import SessionCipher, session_ring
from app.modules.identity_access.infra.keycloak_admin import KeycloakAdmin
from app.modules.identity_access.infra.models import User
from app.modules.identity_access.infra.oidc import OidcClient
from app.modules.identity_access.infra.store import SessionStore, ValkeyKeyValue
from app.modules.identity_access.service import (
    break_glass_notifications,
    client_addresses,
    directory,
    domain_notifications,
    erasure_job,
    expiry_alerts,
    expiry_notifications,
    legal_hold,
    mfa,
    person_projection,
    quick_sign_in_settings,
    security_notices,
    service_account_handover,
    sign_in_block_sessions,
    sign_in_import,
    sign_in_log,
    support_grant_job,
    support_grant_notifications,
    verified_domains,
)
from app.modules.identity_access.service.access_explained import (
    AccessExplained,
    DroppedGrant,
    ExplainedGrant,
    Origin,
    explain_grants,
)
from app.modules.identity_access.service.auth import SESSIONS_CHANGED, AuthService
from app.modules.identity_access.service.authz_consumer import AUTHZ_INVALIDATION
from app.modules.identity_access.service.cost_rates import cost_rate
from app.modules.identity_access.service.directory import (
    MailRecipient,
    NotifiablePerson,
    active_staff_user_ids,
    active_user_ids,
    api_key_names,
    direct_reports,
    display_names,
    existing_role_ids,
    mail_recipients,
    notifiable_people,
    people_matching,
    service_account_ids,
    user_contacts,
    user_names,
)
from app.modules.identity_access.service.directory_people import (
    ErasedPerson,
    LeaverOutcome,
    SyncedPerson,
    directory_leaver,
    directory_returner,
    release_from_directory,
    sync_directory_person,
)
from app.modules.identity_access.service.duties import DutyLookup, OpenDuty, register_duties
from app.modules.identity_access.service.federation import (
    FederationFailed,
    FederationNotInstalled,
    check_ldap_federation,
    federated_users,
    federation_installed,
    put_ldap_federation,
    remove_ldap_federation,
    sync_ldap_federation,
)
from app.modules.identity_access.service.field_access import (
    RuleableField,
    register_field_catalogue,
    register_rule_listener,
    restricted_fields,
)
from app.modules.identity_access.service.first_admin import (
    FirstAdmin,
    bootstrap_first_admin,
    set_first_admin_password,
)
from app.modules.identity_access.service.group_mappings import (
    create_mapping as create_group_mapping,
)
from app.modules.identity_access.service.group_mappings import (
    follow as follow_groups,
)
from app.modules.identity_access.service.group_mappings import (
    holders as group_mapping_holders,
)
from app.modules.identity_access.service.group_mappings import (
    list_mappings as list_group_mappings,
)
from app.modules.identity_access.service.group_mappings import (
    mapped_external_groups,
    register_group_source,
    register_source_freshness,
)
from app.modules.identity_access.service.group_mappings import (
    remove_mapping as remove_group_mapping,
)
from app.modules.identity_access.service.group_mappings import (
    rename_mapping as rename_group_mapping,
)
from app.modules.identity_access.service.keycloak_logout import KEYCLOAK_SESSION_END
from app.modules.identity_access.service.legal_hold import person_held
from app.modules.identity_access.service.masking import contacts_masked, names_masked
from app.modules.identity_access.service.password_policy import PASSWORD_POLICY_APPLY
from app.modules.identity_access.service.people import (
    Placement,
    create_requester_from_mail,
    person_by_email,
    person_placement,
    register_people_usage,
)
from app.modules.identity_access.service.people_import import (
    WHEN_READ_ONLY as PEOPLE_IMPORTS_WHEN_READ_ONLY,
)
from app.modules.identity_access.service.people_import import run_people_imports
from app.modules.identity_access.service.person_data import (
    ERASE_BATCH,
    MENTION_BATCH,
    REQUIRED_MENTION_PORTS,
    REQUIRED_PORTS,
    ErasureBatch,
    ErasureStepFailed,
    Mention,
    MentionBatch,
    PersonData,
    PersonMentions,
    person_holdings,
    register_holdings,
    register_mentions,
    register_outside_view,
    register_person_data,
)
from app.modules.identity_access.service.person_data_ports import register_lane_b_ports
from app.modules.identity_access.service.person_mention_ports import (
    register_lane_b_mention_ports,
)
from app.modules.identity_access.service.policy import (
    BlockReason,
    FieldRule,
    PolicyService,
    ResourceType,
    SodRule,
    ValkeySubjectCache,
    authorize,
    authorize_stored,
    grant_predicates,
    require,
    scope_filter,
    unrestricted,
    visible,
)
from app.modules.identity_access.service.projection_scope import (
    UnboundColumnError,
    rebound,
    scope_filter_on,
)
from app.modules.identity_access.service.realtime import CHANNELS, ROUTES
from app.modules.identity_access.service.resource_access import (
    AccessCriteria,
    register_access_criteria,
)
from app.modules.identity_access.service.role_members import role_member_ids
from app.modules.identity_access.service.roles import (
    RoleName,
    ServiceRole,
    check_group_grantable,
    guard_group_disable,
    member_guard,
    role_names,
    roles_for_service,
    use_policy,
)
from app.modules.identity_access.service.security_overview import register_seal_counter
from app.modules.identity_access.service.service_identities import (
    ServiceIdentityView,
    assign_service_identity_role,
    create_service_identity,
    remove_service_identity_role,
    rename_service_identity,
    service_identity,
    set_service_identity_active,
)
from app.modules.identity_access.service.session_keys import (
    announce_session_keys,
    sync_session_keys,
)
from app.modules.identity_access.service.users import count_technicians
from app.modules.identity_access.service.worker_sessions import (
    TenantSessionEnder,
    worker_session_ender,
)
from app.modules.licensing import Feature, entitled_features
from app.modules.organization import (
    memberships,
    register_audience_resolver,
    register_group_disable_guard,
    register_member_guard,
    register_site_people_counter,
    unregister_audience_resolver,
    unregister_group_disable_guard,
    unregister_member_guard,
    unregister_site_people_counter,
)
from app.shared.clock import system_clock
from app.shared.erasure import ERASED_ON_REQUEST
from app.shared.labels import missing_labels
from app.shared.realtime import (
    CENTRIFUGO_STATE,
    SESSION_ENDED,
    CentrifugoClient,
    CentrifugoError,
    Publish,
    personal,
    realtime_user,
)
from app.shared.schedules import ScheduleSpec
from app.shared.tenants import Keep

# Read-only licences (ADR-055, D-201): what this module keeps running.
_KEEP_SECURITY = Keep("D-201: security and audit keep running")
_KEEP_ERASURE = Keep("D-201: erasure and privacy keep running")

log = get_logger(__name__)


def build_catalogue(registry: ModuleRegistry) -> Catalogue:
    """Every module's permissions plus the reserved ITSM ones, validated (fails startup if bad)."""
    specs = [spec for module in registry.modules for spec in module.permissions]
    return Catalogue.build(specs, frozenset(f.value for f in Feature))


async def _members(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    admitted_managed: frozenset[uuid.UUID] | None = None,
) -> tuple[frozenset[uuid.UUID], frozenset[uuid.UUID]]:
    found = await memberships(session, user_id, admitted_managed=admitted_managed)
    return found.site_ids, found.group_ids


@functools.cache
def _worker_policy() -> PolicyService:
    """The API's policy compiler for code without the app (workers, jobs): no cache, no pool."""
    registry = ModuleRegistry.from_specs(discover_modules())
    return PolicyService(
        None,
        build_catalogue(registry),
        memberships=_members,
        entitled_features=entitled_features,
        resources={"users": directory.USERS},
    )


def worker_policy() -> PolicyService:
    """The policy service for code without the app (workers, jobs), as the API decides.

    For example the `holders` of an incident made from mail (WP-024).
    """
    return _worker_policy()


async def subject_for(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    source: AccessSource = NO_SIGN_IN,
) -> Subject:
    """The user's compiled subject, read from the database now (no cache), for workers and jobs.

    The very compile the API uses (same catalogue, roles, memberships and entitlements), so a
    worker applying a user's scope (exports, scheduled reports; D-052) decides exactly as the API
    would. A deactivated or deleted user gets the subject that may do nothing. `session` is a
    tenant session of `tenant_id`.

    `source` (WP-057 S5c-1b, D-188): work without a session is the strict side, so access an SSO
    group mapping gives never applies to a job, even one started in an SSO session (lane B's
    condition 4), nor to an act off-session such as an approval by mail (Q1). Only "could act"
    questions (who is told of a record) pass `ANY_SOURCE` (lane B's condition 2, option a).

    Which source each entry point compiles with (lane B's #637 review):
    - every request (routes, the realtime tokens, lists, search, AI, reports, exports read in the
      request): the session's own, through `PolicyService.subject_for(request, context)`;
    - `/auth/me`: the session's own (`access_source_of(session)`);
    - notification `access()` checks (every `*_notifications` module, mail summaries):
      `ANY_SOURCE`;
    - everything else here (mail approvals, inbound mail, action links, bulk and import jobs,
      workflow runs, erasure): the default, `NO_SIGN_IN`. A missed path is a denial, never a leak.
    """
    return await _worker_policy().compile(session, tenant_id, user_id, source=source)


async def explain_access(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    source: AccessSource = ANY_SOURCE,
) -> AccessExplained:
    """Why a person holds what they hold (ADM-024 (A)), for other modules' explanations.

    The very compile the API uses (`explain_grants` over `PolicyService.collect`), so a record's
    "who may see it, and why" (ADM-024 (B), work_items) is answered by the same rules that decide
    it. `session` is a tenant session of `tenant_id`: a person of another tenant is `not_found`.
    """
    return await explain_grants(session, _worker_policy(), tenant_id, user_id, source=source)


@dataclass(frozen=True)
class AudienceProfile:
    """Who a person is, for an audience rule (CAT-015): their department, sites, groups, roles."""

    department_id: uuid.UUID | None
    site_ids: frozenset[uuid.UUID]
    group_ids: frozenset[uuid.UUID]
    role_ids: frozenset[uuid.UUID]


async def department_of(session: AsyncSession, user_id: uuid.UUID) -> uuid.UUID | None:
    """The person's department in the session's tenant (one indexed lookup; CAT-015 browse).

    For the signed-in viewer, whose sites, groups and roles their subject already holds; None
    for no department or no such live person.
    """
    found: uuid.UUID | None = await session.scalar(
        select(User.department_id).where(
            User.id == user_id,
            User.deleted_at.is_(None),
            User.status == "active",
            User.user_type.not_in(NOT_PEOPLE),
        )
    )
    return found


async def audience_profile(
    session: AsyncSession, tenant_id: uuid.UUID, user_id: uuid.UUID
) -> AudienceProfile | None:
    """The person's audience profile in `tenant_id` (the session's), or None: not a live person.

    For judging someone who is not the one signed in (a request made on their behalf, CAT-015
    AC2). Sites, groups and roles come from the very compile the API uses, on the strict side
    (`subject_for`'s NO_SIGN_IN: access an SSO group mapping gives never counts without a sign-in),
    so an audience rule never sees more of a person than their own sign-in would. A deactivated
    or deleted user, a service identity or a vendor support account has no profile.
    """
    found = (
        await session.execute(
            select(User.department_id).where(
                User.id == user_id,
                User.deleted_at.is_(None),
                User.status == "active",
                User.user_type.not_in(NOT_PEOPLE),
            )
        )
    ).one_or_none()
    if found is None:
        return None
    subject = await subject_for(session, tenant_id, user_id)
    return AudienceProfile(
        department_id=found.department_id,
        site_ids=subject.site_ids,
        group_ids=subject.group_ids,
        role_ids=subject.role_ids,
    )


def check_catalogue_labels(catalogue: Catalogue, settings: "Settings") -> None:
    """Every permission and permission module has its English and Arabic label (REQ-ADM-016 AC1).

    A missing one stops start-up in dev and test, so it is caught before a screen shows a raw
    code; production only logs it and starts (a label is never worth an outage).
    """
    keys = {
        key
        for permission, spec in catalogue.permissions.items()
        for key in (
            f"permission.{permission}",
            f"permission.{permission}.description",
            f"permission_module.{spec.module}",
        )
    }
    missing = missing_labels(keys, ("en", "ar"))
    if not missing:
        return
    if settings.profile == "production":
        log.warning("permission_labels_missing", missing=missing)
        return
    msg = f"permission labels missing (add them to packages/labels): {', '.join(missing)}"
    raise RuntimeError(msg)


def _start_policy(app: FastAPI, settings: "Settings") -> None:
    """The policy layer (WP-016): needs the database; caches in Valkey when configured."""
    app.state.policy = None
    setattr(app.state, AUTHORIZER_STATE, None)
    app.state.policy_client = None
    catalogue = build_catalogue(app.state.modules)
    check_catalogue_labels(catalogue, settings)
    if app.state.db is None:
        return
    cache = None
    if settings.valkey_url is not None:
        client = valkey_client(settings)
        app.state.policy_client = client
        cache = ValkeySubjectCache(
            client, prefix=settings.valkey_key_prefix, ttl_seconds=AUTHZ_CACHE_TTL_SECONDS
        )
    policy = PolicyService(
        app.state.db,
        catalogue,
        cache=cache,
        memberships=_members,
        entitled_features=entitled_features,
        resources={"users": directory.USERS},
    )
    app.state.policy = policy
    setattr(app.state, AUTHORIZER_STATE, policy)
    register_access_invalidator(policy.invalidate)
    # Adding a member to a group carrying roles needs those roles' rights (WP-042).
    use_policy(policy)
    app.state.member_guard = member_guard(policy)
    register_member_guard(app.state.member_guard)
    register_group_disable_guard(guard_group_disable)
    register_site_people_counter(directory.people_by_site)
    register_audience_resolver(directory.AUDIENCE_RESOLVER)


async def _record_session_keys(app: FastAPI, settings: Settings) -> None:
    """Record the sign-in key ring and audit its changes once (D-162); refuse a key in use."""
    database = getattr(app.state, "db", None)
    ring = session_ring(settings)
    if database is None or ring is None:
        return
    try:
        await sync_session_keys(database, ring.ids)
    except (DBAPIError, OSError):
        # The database is down or not migrated yet: the ring still works, the record waits for
        # the next start. A key still in use (KeyStillInUseError) is never caught here.
        log.warning("session_keys_not_recorded", exc_info=True)


async def _record_quick_sign_in(app: FastAPI, settings: Settings) -> None:
    """D-245: the dev-only quick sign-in offered to each QA tenant at this start, audited."""
    database = getattr(app.state, "db", None)
    if database is not None:
        await quick_sign_in_settings.record_availability(database, settings)


async def _startup(app: FastAPI) -> None:
    settings: Settings = app.state.settings
    _start_policy(app, settings)
    await _record_session_keys(app, settings)
    await _record_quick_sign_in(app, settings)
    app.state.auth = None
    # Keycloak's admin API as the identity service account (WP-039); None until it is set up.
    app.state.identity_admin = KeycloakAdmin.from_settings(settings)
    if not settings.auth_configured:
        return
    cipher = SessionCipher.from_settings(settings)
    if settings.oidc_issuer is None or settings.valkey_url is None or cipher is None:
        return  # unreachable: auth_configured checked these; narrows the types for mypy
    http = httpx.AsyncClient(timeout=settings.oidc_timeout_seconds, follow_redirects=False)
    kv = valkey_client(settings)
    service = AuthService(
        settings=settings,
        store=SessionStore(ValkeyKeyValue(kv), cipher),
        oidc=OidcClient(settings.oidc_issuer, http, settings.oidc_internal_url),
        database=app.state.db,
        clock=system_clock,
        cookie_name=cookie_name(settings),
    )
    if app.state.policy is not None:
        service.on_roles_mapped = app.state.policy.invalidate

    async def end_realtime(tenant_id: uuid.UUID, user_id: uuid.UUID) -> None:
        # Looked up per call: the realtime client is set up by its own startup (best effort).
        client: CentrifugoClient | None = getattr(app.state, CENTRIFUGO_STATE, None)
        if client is None:
            return
        try:
            await client.disconnect(
                realtime_user(tenant_id, user_id), SESSION_ENDED, "access ended"
            )
        except CentrifugoError:
            log.warning("realtime_disconnect_failed", exc_info=True)

    async def sessions_changed(tenant_id: uuid.UUID, user_id: uuid.UUID) -> None:
        # Sessions live in Valkey, not in a table, so there is no outbox row to follow: a direct,
        # best-effort signal on the person's own channel (IDs only, §8; the list is refetched).
        client: CentrifugoClient | None = getattr(app.state, CENTRIFUGO_STATE, None)
        if client is None:
            return
        data = {"type": SESSIONS_CHANGED, "ids": [], "fields": []}
        try:
            await client.publish(Publish(personal(tenant_id, user_id).name, data))
        except CentrifugoError:
            log.warning("sessions_changed_signal_failed", exc_info=True)

    service.end_realtime = end_realtime
    service.sessions_changed = sessions_changed
    service.identity_admin = app.state.identity_admin
    app.state.auth = service
    app.state.auth_clients = (http, kv)
    setattr(app.state, SESSION_RESOLVER_STATE, service.resolve)


async def _shutdown(app: FastAPI) -> None:
    policy = getattr(app.state, "policy", None)
    if policy is not None:
        unregister_access_invalidator(policy.invalidate)
    guard = getattr(app.state, "member_guard", None)
    if guard is not None:
        unregister_member_guard(guard)
    unregister_group_disable_guard(guard_group_disable)
    unregister_site_people_counter(directory.people_by_site)
    unregister_audience_resolver(directory.AUDIENCE_RESOLVER)
    use_policy(None)
    policy_client = getattr(app.state, "policy_client", None)
    if policy_client is not None:
        await policy_client.aclose()
    identity_admin = getattr(app.state, "identity_admin", None)
    if identity_admin is not None:
        await identity_admin.close()
    clients = getattr(app.state, "auth_clients", None)
    if clients is not None:
        http, kv = clients
        await http.aclose()
        await kv.aclose()


break_glass_notifications.register()  # other admins hear of a break-glass sign-in (WP-057 S1b)
support_grant_notifications.register()  # every admin hears of vendor support access (D-173 (8))
sign_in_log.register_siem_source()  # sign-ins reach the SIEM stream (WP-057 S5a)
security_notices.register()  # a person hears of a sign-in from a new device (WP-057 S2b-1)
register_lane_b_ports()  # GDPR erasure: identity, organisation, audit, files, links, lists
register_lane_b_mention_ports()  # GDPR mentions report (S1b): other people's profiles, file names
expiry_notifications.register()  # admins hear before a sign-in certificate or secret runs out
domain_notifications.register()  # admins hear when a verified domain lapses (WP-057 S5d)
service_account_handover.register()  # admins hear when a service account needs a new owner
person_projection.register()  # people's names in other modules' reports (ADR-056)

module = ModuleSpec(
    name="identity_access",
    routers=[
        security_overview_router,  # WP-057 S4d: the security overview
        verified_domains_router,  # WP-057 S5d: verified e-mail domains (REQ-SEC-010)
        field_access_router,  # ADR-047: field access per role (WP-046a S7)
        group_mappings_router,  # WP-057 S5c: roles and groups from external groups
        my_access_router,  # WP-057 S5c-1b: access that applies only through another sign-in
        resource_access_router,  # ADR-053: fine-grained access to assets and CIs
        router,
        quick_router,  # dev-only quick sign-in: 404 unless on and local (D-151)
        people_router,
        users_router,
        cost_rates_router,
        imports_router,
        access_router,
        access_settings_router,
        identity_router,
        invite_links_router,  # WP-057 S2b-2: a copied invite link's set-password (REQ-SEC-021)
        account_router,
        api_keys_router,
        service_accounts_router,
        support_grants_router,
        previews_router,
        support_public_router,
        realtime_router,
        privacy_router,  # legal hold and GDPR erasure (D-171, ADR-052)
        erasures_router,
    ],
    on_startup=[_startup],
    on_shutdown=[_shutdown],
    events=EVENTS,
    consumers=[
        AUTHZ_INVALIDATION,
        PASSWORD_POLICY_APPLY,
        mfa.MFA_ROLES,
        sign_in_log.PERSON_ERASED,
        KEYCLOAK_SESSION_END,
        service_account_handover.OWNER_LEFT,
        verified_domains.DOMAIN_SYNC,
        # ADR-031, D-190: a tenant's addresses may have changed: marked pending for the job.
        client_addresses.CLIENT_ADDRESSES,
        # D-190: each tenant's own audit entry for what the address job changed (as the app role).
        client_addresses.ADDRESSES_AUDIT,
    ],
    # Realtime (WP-011): who may join which channel, and what identity events show on screens.
    channels=CHANNELS,
    realtime=ROUTES,
    # Own permissions plus the reserved ITSM ones (moved to their modules as they arrive).
    permissions=IDENTITY_PERMISSIONS + RESERVED_PERMISSIONS,
    # Licensed technician seats (WP-009); requesters are never counted.
    usage_counters={"technicians": count_technicians},
    schedules=[
        ScheduleSpec(
            "identity_access__sign_in_log_purge",
            86400,
            sign_in_log.purge_schedule,
            when_read_only=_KEEP_ERASURE,
        ),
        ScheduleSpec(
            "identity_access__people_imports",
            5,
            run_people_imports,
            when_read_only=PEOPLE_IMPORTS_WHEN_READ_ONLY,
        ),
        # D-209 condition 2: a blocked person's Keycloak sessions end, retried until done.
        ScheduleSpec(
            "identity_access__sign_in_block_sessions",
            sign_in_block_sessions.INTERVAL_SECONDS,
            sign_in_block_sessions.sweep,
            when_read_only=sign_in_block_sessions.WHEN_READ_ONLY,
        ),
        # Keycloak's login errors into the sign-in log (WP-057 S1b; supportx-events, view-events).
        ScheduleSpec(
            "identity_access__sign_in_import",
            60,
            sign_in_import.import_schedule,
            when_read_only=_KEEP_SECURITY,
        ),
        # Past the MFA grace period: Keycloak's enrol actions (WP-039 session 3, REQ-SEC-024).
        ScheduleSpec(
            "identity_access__mfa_enforce",
            3600,
            mfa.enforce_schedule,
            when_read_only=_KEEP_SECURITY,
        ),
        # Sign-in certificates and client secrets about to run out (WP-057 S2b-2, REQ-SEC-011).
        ScheduleSpec(
            "identity_access__expiry_alerts",
            86400,
            expiry_alerts.expiry_schedule,
            when_read_only=_KEEP_SECURITY,
        ),
        # REQ-SEC-010 (WP-057 S5d): domain checks, lapses and the Keycloak reconcile.
        ScheduleSpec(
            "identity_access__verified_domains",
            86400,
            verified_domains.check_schedule,
            when_read_only=_KEEP_SECURITY,
        ),
        # ADR-031: the clients' tenant addresses are registered by the short job, not the worker
        # (D-190: no long-running Keycloak credential; workers/sign_in_addresses.py).
        # Sign-in key ring changes claimed at start-up, into every tenant's audit log (D-162).
        ScheduleSpec(
            "identity_access__session_key_announce",
            30,
            announce_session_keys,
            when_read_only=_KEEP_SECURITY,
        ),
        # GDPR erasures (ADR-052): expire unapproved requests, run approved ones step by step.
        ScheduleSpec(
            "identity_access__person_erasures",
            30,
            erasure_job.erasure_schedule,
            when_read_only=_KEEP_ERASURE,
        ),
        # WP-057 S4c-1 (D-173): grants end within 30 s; removals retried; stuck ones told once.
        ScheduleSpec(
            "identity_access__support_grants",
            support_grant_job.EVERY_SECONDS,
            support_grant_job.support_grant_schedule,
            when_read_only=_KEEP_SECURITY,
        ),
    ],
)

# Compiled permissions are refreshed through events at the latest after this (seconds); the
# generation bump makes changes visible far sooner (see service/policy.py).
AUTHZ_CACHE_TTL_SECONDS = 300

register_people_usage()

# D-190: the sign-in address registration job (workers/sign_in_addresses.py), the only process
# that writes tenant addresses to Keycloak.
run_sign_in_address_job = client_addresses.run_with_key_file
SIGN_IN_ADDRESS_JOB_MODES = client_addresses.MODES
# WP-014b: the job is never scraped; the consumer worker's gauges read its health here (counts).
sign_in_address_job_health = client_addresses.job_health
SignInAddressJobHealth = client_addresses.JobHealth

__all__ = [
    "ASSET_MANAGER",
    "CHANGE_MANAGER",
    "DEPARTMENT_VIEWER",
    "ERASED_ON_REQUEST",
    "ERASE_BATCH",
    "KNOWLEDGE_MANAGER",
    "MENTION_BATCH",
    "PROBLEM_MANAGER",
    "PURCHASE_MANAGER",
    "RELEASE_MANAGER",
    "REPORT_VIEWER",
    "REQUIRED_MENTION_PORTS",
    "REQUIRED_PORTS",
    "SERVICE_DESK_MANAGER",
    "SIGN_IN_ADDRESS_JOB_MODES",
    "SITE_ADMIN",
    "TEAM_LEAD",
    "AccessCriteria",
    "AccessExplained",
    "AccessRule",
    "AudienceProfile",
    "BlockReason",
    "DroppedGrant",
    "DutyLookup",
    "ErasedPerson",
    "ErasureBatch",
    "ErasureStepFailed",
    "ExplainedGrant",
    "FederationFailed",
    "FederationNotInstalled",
    "FieldRule",
    "FirstAdmin",
    "GroupSourceKind",
    "KeycloakAdmin",
    "LeaverOutcome",
    "MailRecipient",
    "Mention",
    "MentionBatch",
    "MentionMatchKind",
    "MentionTerms",
    "NotifiablePerson",
    "OpenDuty",
    "Origin",
    "PersonData",
    "PersonMentions",
    "Placement",
    "PolicyService",
    "RecordFacts",
    "ResourceType",
    "RoleName",
    "RuleExplained",
    "RuleableField",
    "ServiceIdentityView",
    "ServiceRole",
    "ServiceRoleOut",
    "ServiceRolesOut",
    "SignInAddressJobHealth",
    "SodRule",
    "Subject",
    "SyncedPerson",
    "TenantSessionEnder",
    "UnboundColumnError",
    "UserType",
    "active_staff_user_ids",
    "active_user_ids",
    "api_key_names",
    "assign_service_identity_role",
    "audience_profile",
    "authorize",
    "authorize_stored",
    "bootstrap_first_admin",
    "check_group_grantable",
    "check_ldap_federation",
    "contacts_masked",
    "cost_rate",
    "count_matches",
    "count_matches_html",
    "create_group_mapping",
    "create_requester_from_mail",
    "create_service_identity",
    "department_of",
    "direct_reports",
    "directory_leaver",
    "directory_returner",
    "display_names",
    "existing_role_ids",
    "explain_access",
    "explain_rule",
    "federated_users",
    "federation_installed",
    "follow_groups",
    "get_policy",
    "grant_predicates",
    "group_mapping_holders",
    "legal_hold",
    "list_group_mappings",
    "mail_recipients",
    "mapped_external_groups",
    "may_preview",
    "module",
    "names_masked",
    "notifiable_people",
    "people_matching",
    "person_by_email",
    "person_held",
    "person_holdings",
    "person_placement",
    "put_ldap_federation",
    "rebound",
    "redact_html",
    "redact_matches",
    "register_access_criteria",
    "register_duties",
    "register_field_catalogue",
    "register_group_source",
    "register_holdings",
    "register_mentions",
    "register_outside_view",
    "register_person_data",
    "register_rule_listener",
    "register_seal_counter",
    "register_source_freshness",
    "release_from_directory",
    "remove_group_mapping",
    "remove_ldap_federation",
    "remove_service_identity_role",
    "rename_group_mapping",
    "rename_service_identity",
    "require",
    "restricted_fields",
    "role_member_ids",
    "role_names",
    "roles_for_service",
    "run_sign_in_address_job",
    "scope_filter",
    "scope_filter_on",
    "service_account_ids",
    "service_identity",
    "service_roles_out",
    "set_first_admin_password",
    "set_service_identity_active",
    "sign_in_address_job_health",
    "subject_for",
    "sync_directory_person",
    "sync_ldap_federation",
    "unrestricted",
    "user_contacts",
    "user_names",
    "visible",
    "worker_policy",
    "worker_session_ender",
]
