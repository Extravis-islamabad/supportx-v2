"""The installer's first administrator (POC; the coordinator's 5 conditions, lane C blocks).

`workers.first_tenant` calls `bootstrap_first_admin` in the new tenant's session, after the
licence is imported (no read-only exception: a technician takes a seat like any other):

1. the tenant's Keycloak organization (alias = slug, `tenant_id` attribute, the admin's domain,
   unverified: the operator confirmed it, the installer checked it is the admin's);
2. the person, a technician holding tenant_admin (`create_person`, then the system role), with
   the operator's first and last name: Keycloak's user profile requires both, so without them its
   first screen after the password change was a half-empty profile form (the rehearsal);
3. their Keycloak account in the organization, with a ONE-TIME password: temporary, so Keycloak
   makes them choose their own at first sign-in (UPDATE_PASSWORD), and the tenant's MFA policy
   applies at that sign-in as to everyone (the BFF enforces it, D-209);
4. audit entries in the tenant's log, actor `system`: `user.created` (with `first_admin` and
   whether the tenant was made now), `user.role_assigned` (tenant_admin), and on a deliberate
   `reset` `user.password_reset_forced`.

**Idempotent:** a re-run with the same slug and email changes nothing and returns no password;
an account that already has a password keeps it unless `reset` (the `--reset-admin` flag) asks.
**Never logged or stored:** the password (returned once, to the operator's terminal) and the
email address (structured logs carry IDs only; the audit entry's details hold none).
"""

import dataclasses
import secrets
import string
import uuid
from dataclasses import dataclass
from typing import Literal, Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict
from app.core.logging import get_logger
from app.modules.audit import WORKER, AuditActorType, record
from app.modules.identity_access.domain.identity import UserType
from app.modules.identity_access.domain.permissions import TENANT_ADMIN
from app.modules.identity_access.infra.keycloak_admin import (
    IdentityAdmin,
    KeycloakUser,
    Organization,
)
from app.modules.identity_access.infra.models import User
from app.modules.identity_access.service.people import create_person
from app.modules.identity_access.service.roles import _tenant_admin_holders, grant_system_role
from app.modules.organization import get_current_tenant

log = get_logger(__name__)

SET_PASSWORD = "UPDATE_PASSWORD"  # noqa: S105 - a Keycloak required action's name
PASSWORD_LENGTH = 20
SYMBOLS = "-_.!@#"
FACTS = WORKER  # no request: the installer's command, run in a worker pod
Outcome = Literal["created", "unchanged", "reset"]


class OrganizationMaker(IdentityAdmin, Protocol):
    """The admin client, with the one call only the installer needs (KeycloakAdmin has it)."""

    async def create_organization(  # noqa: D102 - see KeycloakAdmin
        self, *, name: str, slug: str, tenant_id: str, domain: str
    ) -> Organization: ...

    async def external_links(self, user_id: str) -> list[str]: ...  # noqa: D102 - see KeycloakAdmin


@dataclass(frozen=True)
class FirstAdmin:
    """What happened; `password` only when one was set now (shown once, never kept)."""

    organization: Literal["created", "unchanged"]
    admin: Outcome
    user_id: uuid.UUID
    password: str | None
    account: str = ""
    # A one-time password is due (a new account, one never given one, or --reset-admin); set by
    # `set_first_admin_password` AFTER this step commits, so the person holds the account by ID
    # first and a failure in between never strands a password nobody saw (lane A's re-read).
    password_due: bool = False
    reset: bool = False


async def _ours(
    admin: OrganizationMaker, found: KeycloakUser, person: User | None, tenant: str
) -> bool:
    """Whether an existing Keycloak account may be the first admin's: never another's.

    Yes when this tenant's person already holds it by ID (a re-run, or the admin signed in), or
    when it is an orphan an earlier run made and left before its record: a member of THIS
    tenant's organization only, with no credential of any type and no identity provider or
    directory link. An account in no organization is never taken (an SSO, federated or
    admin-made user looks exactly like that; the coordinator).
    """
    if person is not None and person.external_subject == found.id:
        return True
    if found.has_password or await admin.member_tenants(found.id) != [tenant]:
        return False
    return not await admin.credentials(found.id) and not await admin.external_links(found.id)


def one_time_password() -> str:
    """20 characters from the OS's CSPRNG, with every class a realm policy may ask for."""
    pools = (string.ascii_uppercase, string.ascii_lowercase, string.digits, SYMBOLS)
    chars = [secrets.choice(pool) for pool in pools]
    alphabet = "".join(pools)
    chars += [secrets.choice(alphabet) for _ in range(PASSWORD_LENGTH - len(chars))]
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


async def bootstrap_first_admin(  # noqa: PLR0913 - the tenant, the admin and the flags
    session: AsyncSession,
    admin: OrganizationMaker,
    *,
    email: str,
    first_name: str,
    last_name: str,
    domain: str,
    tenant_created: bool,
    reset: bool,
) -> FirstAdmin:
    """The first admin of the session's tenant (see the module docstring)."""
    tenant = await get_current_tenant(session)
    # Every refusal before any write (lane A's pre-review, the coordinator: a suspected
    # cross-tenant takeover until re-checked).
    person = await session.scalar(
        select(User).where(User.email == email, User.deleted_at.is_(None))
    )
    if person is not None and person.user_type != UserType.TECHNICIAN.value:
        raise Conflict(code="admin_not_a_technician")  # never tenant_admin to a requester
    if person is not None and person.status != "active":
        raise Conflict(code="admin_inactive")  # never tenant_admin to a deactivated person
    holders = await _tenant_admin_holders(session)
    if holders - ({person.id} if person is not None else set()):
        # The FIRST admin only: a re-run with another address never adds a second one quietly.
        raise Conflict(code="tenant_has_an_admin")
    found = await admin.find_user(email)
    if found is not None and not await _ours(admin, found, person, str(tenant.id)):
        raise Conflict(code="admin_email_in_use")  # another tenant's (or anyone's) account
    existed = await admin.organization(tenant.slug, str(tenant.id))
    organization = existed or await admin.create_organization(
        name=tenant.name, slug=tenant.slug, tenant_id=str(tenant.id), domain=domain
    )
    account = found.id if found is not None else await admin.create_user(
        email=email, first_name=first_name, last_name=last_name, locale="en",
        email_verified=False,  # nothing has reached that mailbox
    )  # fmt: skip
    await admin.add_member(organization.id, account)
    made_person = person is None
    if person is None:
        person = await create_person(
            session, {"email": email, "first_name": first_name, "last_name": last_name},
            user_type=UserType.TECHNICIAN, source="admin",
        )  # fmt: skip
        await record(
            session, action_code="user.created", facts=FACTS, object_type="user",
            object_id=person.id, actor=(AuditActorType.SYSTEM, None),
            details={"first_admin": True, "tenant_created": tenant_created},
        )  # fmt: skip
    if person.external_subject is None:
        # The account by ID (Keycloak's subject): sign-in finds the person by it, and a re-run
        # reuses only this account (`_ours`).
        person.external_subject = account
        await session.flush()
    if await grant_system_role(session, person.id, TENANT_ADMIN):
        await record(
            session, action_code="user.role_assigned", facts=FACTS, object_type="user",
            object_id=person.id, actor=(AuditActorType.SYSTEM, None),
            details={"role": TENANT_ADMIN, "first_admin": True},
        )  # fmt: skip
    due = found is None or not found.has_password or reset
    is_reset = due and found is not None and found.has_password
    outcome: Outcome = ("reset" if is_reset else "created") if due or made_person else "unchanged"
    log.info(
        "first_admin_done",
        tenant_id=str(tenant.id),
        user_id=str(person.id),
        organization="unchanged" if existed else "created",
        admin=outcome,
    )  # IDs and outcomes only: never the address or the password
    return FirstAdmin(
        organization="unchanged" if existed else "created",
        admin=outcome,
        user_id=person.id,
        password=None,
        account=account,
        password_due=due,
        reset=is_reset,
    )


async def set_first_admin_password(
    session: AsyncSession, admin: OrganizationMaker, done: FirstAdmin
) -> FirstAdmin:
    """The one-time password, once the admin's record is committed (the caller's second step).

    Temporary (Keycloak asks for a new one at the first sign-in) and UPDATE_PASSWORD explicitly.
    On --reset-admin the account's sessions end too, audited. Returns `done` with the password.
    """
    if not done.password_due:
        return done
    password = one_time_password()
    await admin.set_password(done.account, password, temporary=True)
    await admin.require_actions(done.account, [SET_PASSWORD])
    if done.reset:
        await admin.logout_user(done.account)  # a new password ends the old sessions too
        await record(
            session, action_code="user.password_reset_forced", facts=FACTS, object_type="user",
            object_id=done.user_id, actor=(AuditActorType.SYSTEM, None),
            details={"first_admin": True, "by": "installer", "sessions_ended": True},
        )  # fmt: skip
    return dataclasses.replace(done, password=password)
