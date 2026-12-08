"""MFA policy and status (WP-039 session 3; REQ-SEC-022, 024, 025; domain/mfa.py).

Who must enrol is SupportX's; the authenticator and recovery codes are Keycloak's.

- **Policy:** a mode per role (Admin > Sign-in and security, `identity.manage`); no row means the
  Appendix A default. Saving one role's mode re-checks everyone holding that role.
- **People:** `users.mfa_required_since` starts the grace period when MFA becomes required for
  a person here (a role change, a policy change) and is cleared when it no longer is.
  `users.mfa_enrolled_at` mirrors whether Keycloak holds a second factor (an authenticator app
  or a security key, never a password-free passkey: WP-057 S6a); it is refreshed at
  every sign-in, after the person sets MFA up from My account, and by an admin reset.
- **Enforcement:** past the grace period without an authenticator, Keycloak's own required
  actions (code generator, then recovery codes) are added to the person's account: at their
  next sign-in they enrol before anything else (AC2). The sign-in itself checks it too, so the
  hour between schedule runs never lets anyone in. Required actions are only ever added, never
  removed: another tenant of the same person may require MFA (the strictest tenant wins).
- **Reset** (REQ-SEC-025 AC2, 3): an admin, never for themselves, removes the person's
  authenticator, security keys and recovery codes; they must enrol again at their next
  sign-in. Audited by the route; the person is told by e-mail.
"""

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from markupsafe import Markup
from sqlalchemy import ColumnElement, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import SESSION_TENANT_KEY, Database
from app.core.errors import Conflict, FieldError, NotFound, PermissionDenied, ValidationFailed
from app.core.logging import get_logger
from app.core.tenancy import TenantContext
from app.modules.identity_access.domain import mfa as rules
from app.modules.identity_access.domain.identity import NOT_PEOPLE
from app.modules.identity_access.domain.permissions import SYSTEM_ROLES
from app.modules.identity_access.events import MfaChanged
from app.modules.identity_access.infra.keycloak_admin import (
    IdentityAdmin,
    IdentityAdminNotConfigured,
    IdentityAdminUnavailable,
    KeycloakAdmin,
)
from app.modules.identity_access.infra.models import (
    GroupRole,
    IdentitySettings,
    MfaPolicy,
    Role,
    User,
    UserRole,
)
from app.modules.identity_access.service.policy import UNMAPPED_DEFAULT, held_role_ids
from app.modules.identity_access.service.roles import ensure_system_roles
from app.modules.organization import (
    active_groups,
    email_branding,
    get_current_tenant,
    users_in_groups,
)
from app.shared.events import ConsumerSpec, EventEnvelope, record_event
from app.shared.history import stale_version
from app.shared.ids import new_id
from app.shared.labels import LANGUAGES, html_label, plain_label
from app.shared.mail import Language, OutgoingMail, mail_configured, queue_mail, wrap_html
from app.shared.tenants import Keep

log = get_logger(__name__)


@dataclass(frozen=True)
class RolePolicy:
    """One role's MFA mode and how many of its holders have enrolled (REQ-SEC-024 AC3)."""

    role_id: uuid.UUID
    key: str | None  # system roles: their key; custom roles: None
    name: str
    mode: rules.Mode
    is_default: bool
    holders: int
    enrolled: int
    version: int  # 0: never saved (the default)


async def grace_days(session: AsyncSession) -> int:
    """The tenant's grace period in days (Appendix A default when never saved)."""
    found = await session.scalar(select(IdentitySettings.mfa_grace_days))
    return rules.GRACE_DAYS_DEFAULT if found is None else int(found)


async def _modes(session: AsyncSession) -> dict[uuid.UUID, tuple[rules.Mode, MfaPolicy | None]]:
    """Every role's mode (saved or default) and its saved row."""
    roles = (await session.execute(select(Role.id, Role.key, Role.is_system))).all()
    saved = {row.role_id: row for row in await session.scalars(select(MfaPolicy))}
    found: dict[uuid.UUID, tuple[rules.Mode, MfaPolicy | None]] = {}
    for role in roles:
        row = saved.get(role.id)
        mode: rules.Mode = (
            row.mode  # type: ignore[assignment]  # the column's check constraint holds the codes
            if row is not None
            else rules.default_mode(role.key if role.is_system else None)
        )
        found[role.id] = (mode, row)
    return found


async def person_mode(session: AsyncSession, user_id: uuid.UUID) -> rules.Mode:
    """The strictest mode of the person's roles here (unmapped people: their type's role)."""
    person = (
        await session.execute(
            select(User.user_type, User.roles_mapped_at).where(User.id == user_id)
        )
    ).one_or_none()
    if person is None:
        return "off"
    # Their own roles and those of the active groups they belong to (WP-042), by the compile's
    # own rule, every managed role included: a tenant admin reached through a group is held to
    # the admin policy (item 71; it once read only their own roles).
    role_ids = await held_role_ids(session, user_id)
    modes = await _modes(session)
    if not role_ids and person.roles_mapped_at is None:
        return rules.default_mode(UNMAPPED_DEFAULT[person.user_type])
    return rules.strictest([modes[role_id][0] for role_id in role_ids if role_id in modes])


async def holders_by_role(session: AsyncSession) -> dict[uuid.UUID, set[uuid.UUID]]:
    """{role: the active people holding it}, directly or through an active group (WP-042).

    The holders `held_roles_clause` gives, seen from the role's side: the MFA card's counts and a
    policy change's recompute reach a role's group members too (item 71).
    """
    live = select(User.id).where(User.status == "active", User.deleted_at.is_(None))
    found: dict[uuid.UUID, set[uuid.UUID]] = {}
    for row in await session.execute(
        select(UserRole.role_id, UserRole.user_id).where(UserRole.user_id.in_(live))
    ):
        found.setdefault(row.role_id, set()).add(row.user_id)
    carried = (await session.execute(select(GroupRole.group_id, GroupRole.role_id))).all()
    for group_id in await active_groups(session, frozenset(r.group_id for r in carried)):
        members = set(
            await session.scalars(
                select(User.id).where(
                    User.id.in_(users_in_groups(frozenset({group_id}))), User.id.in_(live)
                )
            )
        )
        for row in carried:
            if row.group_id == group_id:
                found.setdefault(row.role_id, set()).update(members)
    return found


async def _group_members(session: AsyncSession, group_id: uuid.UUID) -> list[uuid.UUID]:
    # A hard-deleted group took its members with it (cascade): nobody is recomputed here and a
    # grace period it started stays set, which over-requires MFA, never under (lane C's note);
    # the person's next role change or the policy's next save recomputes them.
    return list(await session.scalars(users_in_groups(frozenset({group_id}))))


async def list_policies(session: AsyncSession) -> list[RolePolicy]:
    """Every role with its mode and enrolment counts, system roles first."""
    await ensure_system_roles(session)
    modes = await _modes(session)
    roles = (
        await session.execute(
            select(Role.id, Role.key, Role.name, Role.is_system).where(Role.deleted_at.is_(None))
        )
    ).all()
    holders = await holders_by_role(session)
    enrolled = set(
        await session.scalars(
            select(User.id).where(
                User.status == "active",
                User.deleted_at.is_(None),
                User.mfa_enrolled_at.is_not(None),
            )
        )
    )
    counts = {role: (len(people), len(people & enrolled)) for role, people in holders.items()}
    order = {key: index for index, key in enumerate(SYSTEM_ROLES)}
    policies = [
        RolePolicy(
            role_id=role.id,
            key=role.key if role.is_system else None,
            name=role.name,
            mode=modes[role.id][0],
            is_default=modes[role.id][1] is None,
            holders=counts.get(role.id, (0, 0))[0],
            enrolled=counts.get(role.id, (0, 0))[1],
            version=0 if modes[role.id][1] is None else modes[role.id][1].version,  # type: ignore[union-attr]  # checked just before
        )
        for role in roles
    ]
    return sorted(
        policies, key=lambda p: (p.key is None, order.get(p.key or "", 99), p.name.lower())
    )


async def admins_not_enrolled(session: AsyncSession, role_ids: Sequence[uuid.UUID]) -> int:
    """Active people holding any of `role_ids` with no second factor yet, each counted once.

    For the security overview (REQ-SEC-044): administrators whose role requires MFA but who are
    still in the grace period, or past it and stopped at sign-in until they enrol. A role counts
    held directly or through an active group (WP-042), as roles._tenant_admin_holders reads it;
    service and vendor-support accounts never sign in interactively, so they are left out (lane
    B's #825 review).
    """
    if not role_ids:
        return 0
    direct = set(
        await session.scalars(select(UserRole.user_id).where(UserRole.role_id.in_(role_ids)))
    )
    carrying = frozenset(
        await session.scalars(select(GroupRole.group_id).where(GroupRole.role_id.in_(role_ids)))
    )
    active = await active_groups(session, carrying) if carrying else frozenset()
    holders: ColumnElement[bool] = User.id.in_(direct)
    if active:
        holders = or_(holders, User.id.in_(users_in_groups(active)))
    found = await session.scalar(
        select(func.count(func.distinct(User.id))).where(
            holders,
            User.status == "active",
            User.deleted_at.is_(None),
            User.user_type.not_in(NOT_PEOPLE),
            User.mfa_enrolled_at.is_(None),
        )
    )
    return int(found or 0)


async def set_policy(
    session: AsyncSession,
    role_id: uuid.UUID,
    mode: str,
    *,
    expected_version: int,
) -> tuple[RolePolicy, rules.Mode]:
    """Save a role's mode (If-Match: 0 for a role still on its default); the previous mode."""
    if mode not in rules.MODES:
        raise ValidationFailed(
            errors=[
                FieldError(
                    field="mode",
                    code="mfa_mode_invalid",
                    message_key="errors.field.mfa_mode_invalid",
                )
            ]
        )
    role = await session.get(Role, role_id)
    if role is None or role.deleted_at is not None:
        raise NotFound(code="role_not_found")
    row = await session.scalar(
        select(MfaPolicy).where(MfaPolicy.role_id == role_id).with_for_update()
    )
    current = 0 if row is None else row.version
    if current != expected_version:
        if row is not None:
            raise await stale_version(session, row, expected_version=expected_version)
        raise Conflict(
            code="version_conflict",
            params={"expected_version": expected_version, "current_version": current},
        )
    before = rules.default_mode(role.key if role.is_system else None) if row is None else row.mode
    context = session.info[SESSION_TENANT_KEY]
    if row is None:
        row = MfaPolicy(
            id=new_id(),
            tenant_id=context.tenant_id,
            role_id=role_id,
            mode=mode,
            version=1,
            created_by=context.user_id,
            updated_by=context.user_id,
        )
        session.add(row)
    elif row.mode != mode:
        row.mode = mode
        row.version += 1
        row.updated_by = context.user_id
    await session.flush()
    # Everyone the role reaches, through a group too (item 71).
    await recompute(session, (await holders_by_role(session)).get(role_id, set()))
    await record_event(
        session,
        MfaChanged(change="policy", role_id=role_id),
        aggregate_id=context.tenant_id,
        aggregate_version=row.version,
    )
    found = next(p for p in await list_policies(session) if p.role_id == role_id)
    return found, before  # type: ignore[return-value]  # the column's codes


async def recompute(session: AsyncSession, user_ids: Iterable[uuid.UUID]) -> None:
    """Start or clear each person's grace period after a role or policy change."""
    now = datetime.now(UTC)
    for user_id in set(user_ids):
        person = await session.get(User, user_id)
        if person is None:
            continue
        required = await person_mode(session, user_id) == "required"
        if required and person.mfa_required_since is None:
            person.mfa_required_since = now
        elif not required and person.mfa_required_since is not None:
            person.mfa_required_since = None
    await session.flush()


async def status_of(session: AsyncSession, user_id: uuid.UUID) -> rules.MfaStatus:
    """The person's MFA status here from what SupportX knows (no Keycloak call)."""
    person = await session.get(User, user_id)
    if person is None:
        return rules.MfaStatus("off", enrolled=False, due_at=None)
    return rules.status(
        await person_mode(session, user_id),
        enrolled=person.mfa_enrolled_at is not None,
        required_since=person.mfa_required_since,
        grace_days=await grace_days(session),
    )


async def _credentials(
    admin: IdentityAdmin, subject: str
) -> tuple[tuple[str, int | None], ...] | None:
    """The person's credentials as (Keycloak type, `createdDate` ms); None when not reachable."""
    try:
        found = await admin.credentials(subject)
    except (IdentityAdminUnavailable, IdentityAdminNotConfigured):
        log.warning("mfa_credentials_unavailable")
        return None
    return tuple((c.type, c.created_ms) for c in found)


@dataclass(frozen=True)
class Synced:
    """A person's status after `sync`, and whether Keycloak now holds their enrol actions.

    `credentials` are the person's Keycloak credentials (type, set-up time; None: Keycloak not
    asked, then `enrolled_before` is SupportX's record from before this sync): the sign-in uses
    them to tell a factor held before it began from one set up during it (S6a).
    """

    status: rules.MfaStatus
    enforced: bool
    credentials: tuple[tuple[str, int | None], ...] | None = None
    enrolled_before: bool = False

    @property
    def factors_created_ms(self) -> tuple[int | None, ...] | None:
        """When each second factor was set up; None when Keycloak was not asked.

        An authenticator app or a security key; a password-free passkey is not one (S6a).
        """
        if self.credentials is None:
            return None
        return tuple(made for kind, made in self.credentials if kind in rules.SECOND_FACTORS)


async def sync(session: AsyncSession, admin: IdentityAdmin | None, user_id: uuid.UUID) -> Synced:
    """Refresh the person's enrolment from Keycloak, start their grace if due, enforce it.

    Called at sign-in, after the person set MFA up and by the schedule. Past the grace period
    without an authenticator, Keycloak's enrol actions are added to their account.
    """
    person = await session.get(User, user_id)
    if person is None or person.external_subject is None:
        return Synced(await status_of(session, user_id), enforced=False)
    before = person.mfa_enrolled_at is not None
    held = None if admin is None else await _credentials(admin, person.external_subject)
    if held is not None:
        factor = any(kind in rules.SECOND_FACTORS for kind, _made in held)
        person.mfa_enrolled_at = (person.mfa_enrolled_at or datetime.now(UTC)) if factor else None
    await recompute(session, [user_id])
    found = await status_of(session, user_id)
    if not found.must_enrol(datetime.now(UTC)) or admin is None:
        return Synced(found, enforced=False, credentials=held, enrolled_before=before)
    try:
        await admin.require_actions(person.external_subject, list(rules.ENROL_ACTIONS))
    except (IdentityAdminUnavailable, IdentityAdminNotConfigured):
        log.warning("mfa_enrol_actions_unavailable")
        return Synced(found, enforced=False, credentials=held, enrolled_before=before)
    return Synced(found, enforced=True, credentials=held, enrolled_before=before)


async def require_enrolment(
    database: Database, admin: IdentityAdmin | None, tenant_id: uuid.UUID, user_id: uuid.UUID
) -> bool:
    """Add Keycloak's enrol actions now, grace or not; False when Keycloak cannot be told.

    For a mobile sign-in where the tenant asks for a second factor on mobile (REQ-SEC-047).
    """
    if admin is None:
        return False
    async with database.tenant_session(TenantContext(tenant_id, user_id)) as session:
        person = await session.get(User, user_id)
        subject = None if person is None else person.external_subject
    if subject is None:
        return False
    try:
        await admin.require_actions(subject, list(rules.ENROL_ACTIONS))
    except (IdentityAdminUnavailable, IdentityAdminNotConfigured):
        log.warning("mfa_enrol_actions_unavailable")
        return False
    return True


async def on_sign_in(
    database: Database,
    admin: IdentityAdmin | None,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
) -> Synced:
    """The sign-in's MFA check (its own transaction): status, and enforcement when overdue."""
    async with database.tenant_session(TenantContext(tenant_id, user_id)) as session:
        return await sync(session, admin, user_id)


async def enforce_overdue(session: AsyncSession, admin: IdentityAdmin | None) -> int:
    """Schedule: add the enrol actions for everyone here past their grace period (count)."""
    if admin is None:
        return 0
    days = await grace_days(session)
    rows = await session.scalars(
        select(User).where(
            User.mfa_required_since.is_not(None),
            User.mfa_enrolled_at.is_(None),
            User.status == "active",
            User.external_subject.is_not(None),
        )
    )
    now = datetime.now(UTC)
    count = 0
    for person in rows:
        found = rules.status(
            "required",
            enrolled=False,
            required_since=person.mfa_required_since,
            grace_days=days,
        )
        if found.must_enrol(now):
            await admin.require_actions(person.external_subject or "", list(rules.ENROL_ACTIONS))
            count += 1
    return count


async def reset(
    session: AsyncSession,
    admin: IdentityAdmin | None,
    user_id: uuid.UUID,
    *,
    actor_id: uuid.UUID,
) -> User:
    """Remove the person's second factors and recovery codes (REQ-SEC-025); never one's own."""
    if user_id == actor_id:
        raise PermissionDenied(code="mfa_reset_own")
    if admin is None:
        raise IdentityAdminNotConfigured
    person = await session.get(User, user_id)
    if person is None or person.deleted_at is not None:
        raise NotFound(code="user_not_found")
    if person.external_subject is None:
        raise Conflict(code="mfa_reset_not_signed_in")
    for credential in await admin.credentials(person.external_subject):
        if credential.type in rules.MFA_CREDENTIALS | rules.SECOND_FACTORS:
            await admin.delete_credential(person.external_subject, credential.id)
    person.mfa_enrolled_at = None
    if await person_mode(session, user_id) == "required":
        # They had their grace period: enrolling again comes at once, at their next sign-in.
        await admin.require_actions(person.external_subject, list(rules.ENROL_ACTIONS))
    await session.flush()
    context = session.info[SESSION_TENANT_KEY]
    await record_event(
        session,
        MfaChanged(change="reset", user_id=user_id),
        aggregate_id=context.tenant_id,
        aggregate_version=person.version,
    )
    return person


async def notify_reset(session: AsyncSession, settings: Settings, person: User) -> bool:
    """Tell the person their MFA was reset (REQ-SEC-025 AC2), in their language; False if no mail.

    The notice names no admin and carries no link: the person signs in as usual and sets MFA up
    again. Without outgoing mail the reset still stands (the audit entry records it).
    """
    if not person.email or not mail_configured(settings):
        log.warning("mfa_reset_notice_not_sent", reason="no_mail" if person.email else "no_email")
        return False
    language = _language(person.ui_locale or person.locale)
    context = session.info[SESSION_TENANT_KEY]
    brand = await email_branding(session, settings, context.tenant_id, language)
    tenant = await get_current_tenant(session)
    # Mail: no directional marks in the subject or plain text; <bdi> in the HTML part.
    subject = plain_label("mail.mfa_reset.subject", language)
    body = plain_label("mail.mfa_reset.body", language, organisation=tenant.name)
    body_html = html_label("mail.mfa_reset.body", language, organisation=tenant.name)
    await queue_mail(
        session,
        settings,
        OutgoingMail(
            kind="mfa_reset",
            to=(person.email,),
            language=language,
            subject=subject,
            text=body,
            html=wrap_html(
                Markup("<p>{}</p>").format(body_html), brand=brand, language=language, title=subject
            ),
            sender_name=tenant.name,
        ),
    )
    return True


ADDED_AT_SIGN_IN = "user.mfa_added_at_sign_in"  # its audit action (the sign-in route)


async def notify_added_at_sign_in(
    database: Database, settings: Settings, tenant_id: uuid.UUID, user_id: uuid.UUID
) -> bool:
    """Tell the person a second factor was added at their sign-in (ruling (b)); False if no mail.

    Sent when it came beside a credential they already held, so a factor added by someone who
    had only their password does not go unseen. The route audits it (`ADDED_AT_SIGN_IN`).
    """
    async with database.tenant_session(TenantContext(tenant_id, user_id)) as session:
        person = await session.get(User, user_id)
        if person is None:
            return False
        if not person.email or not mail_configured(settings):
            reason = "no_mail" if person.email else "no_email"
            log.warning("mfa_added_notice_not_sent", reason=reason)
            return False
        language = _language(person.ui_locale or person.locale)
        brand = await email_branding(session, settings, tenant_id, language)
        tenant = await get_current_tenant(session)
        # Mail: no directional marks in the subject or plain text; <bdi> in the HTML part.
        subject = plain_label("mail.mfa_added.subject", language)
        body = plain_label("mail.mfa_added.body", language, organisation=tenant.name)
        body_html = html_label("mail.mfa_added.body", language, organisation=tenant.name)
        await queue_mail(
            session,
            settings,
            OutgoingMail(
                kind="mfa_added",
                to=(person.email,),
                language=language,
                subject=subject,
                text=body,
                html=wrap_html(
                    Markup("<p>{}</p>").format(body_html),
                    brand=brand,
                    language=language,
                    title=subject,
                ),
                sender_name=tenant.name,
            ),
        )
        return True


def _language(locale: str | None) -> Language:
    found = (locale or "en").split("-")[0]
    return found if found in LANGUAGES else "en"  # type: ignore[return-value]  # one of LANGUAGES


async def enforce_schedule(database: Database, settings: Settings) -> None:
    """Hourly: in every tenant, people past their grace period get Keycloak's enrol actions."""
    admin = KeycloakAdmin.from_settings(settings)
    if admin is None:
        return
    try:
        async with database.platform_session() as platform:
            tenants = list((await platform.scalars(text("SELECT audit_tenant_ids()"))).all())
        for tenant in tenants:
            async with database.tenant_session(TenantContext(tenant)) as session:
                count = await enforce_overdue(session, admin)
            if count:
                log.info("mfa_enrolment_enforced", tenant_id=str(tenant), people=count)
    except (IdentityAdminUnavailable, IdentityAdminNotConfigured):
        log.warning("mfa_enforcement_unavailable")
    finally:
        await admin.close()


GROUP_MEMBERSHIP = "organization.membership.changed"
GROUP_ROLE = "identity_access.group_role.changed"
GROUP_CHANGED = "organization.support_group.changed"


async def on_roles_changed(envelope: EventEnvelope, session: AsyncSession | None) -> None:
    """Consumer: whatever changes the roles someone holds starts or clears their grace period.

    A role given or taken (their own), joining or leaving a group, a group gaining or losing a
    role, a group turned off or on: the last three reach roles held through groups (item 71).
    """
    assert session is not None  # noqa: S101 - transactional consumer
    payload = envelope.payload
    if envelope.event_type == GROUP_MEMBERSHIP:
        if payload.get("kind") != "group":
            return  # a site membership gives no role
        people: list[uuid.UUID] = [uuid.UUID(str(payload["user_id"]))]
    elif envelope.event_type in (GROUP_ROLE, GROUP_CHANGED):
        people = await _group_members(session, uuid.UUID(str(payload["group_id"])))
    else:
        people = [uuid.UUID(str(payload["user_id"]))]
    await recompute(session, people)


MFA_ROLES = ConsumerSpec(
    name="identity_access__mfa_roles",
    when_read_only=Keep("D-201: security and audit keep running"),
    event_types=(
        "identity_access.user_role.changed",
        "identity_access.user.created",
        GROUP_MEMBERSHIP,
        GROUP_ROLE,
        GROUP_CHANGED,
    ),
    handler=on_roles_changed,
)
