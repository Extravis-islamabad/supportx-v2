"""People administration (WP-021; REQ-ADM-002..005, REQ-ADM-035; D-092).

An admin adds people before they ever sign in (their first sign-in links them by email, see
users.py), edits the person record, makes someone a technician (takes a licence seat), allows or
stops sign-in, and deactivates or reactivates. Nothing is ever deleted: a deactivated person keeps
their records, roles and groups; reactivation shows what they had and keeps only what the admin
confirms.

Every write: one transaction with its event (CLAUDE.md rule b), If-Match on changes (rule g), the
field history (§7.4), and the route audits it. Ending someone's sessions happens after commit.
"""

import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, cast

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.authorization import access_changed
from app.core.database import after_commit
from app.core.errors import Conflict, FieldError, PermissionDenied, ValidationFailed
from app.modules.audit import RequestFacts
from app.modules.identity_access.domain import erasure as erasure_rules
from app.modules.identity_access.domain.identity import PERSON_TYPES, UserType
from app.modules.identity_access.domain.people import (
    DIRECTORY_FIELDS,
    PERSON_FIELDS,
    TEXT_FIELDS,
    UUID_FIELDS,
    Problem,
    clean_text,
    full_name,
    person_problems,
)
from app.modules.identity_access.domain.support_grants import SUPPORT_USER_TYPE
from app.modules.identity_access.events import (
    UserCreatedV3,
    UserSignInBlocked,
    UserSignInUnblocked,
    UserStatusChanged,
    UserUpdated,
)
from app.modules.identity_access.infra.models import PersonErasure, Role, User, UserRole
from app.modules.identity_access.service import api_keys
from app.modules.identity_access.service.directory import (
    USER_RECORD_TYPE,
    UserRepository,
    explain_user_conflict,
)
from app.modules.identity_access.service.invitations import clear_links
from app.modules.identity_access.service.roles import (
    grant_system_role,
    guard_last_admin,
    holds_tenant_admin,
    revoke_roles,
)
from app.modules.licensing import LimitKey, hold_limit, reserve_capacity
from app.modules.organization import (
    active_unit_ids,
    department_site,
    leave_groups,
    memberships,
    register_usage,
)
from app.shared.action_links import revoke_for_recipient
from app.shared.events import record_event
from app.shared.history import Change, Source, record_changes

EndSessions = Callable[[uuid.UUID], Awaitable[None]]

# Every field problem code this module returns (errors.field.<code> labels, checked in CI by
# tests/test_error_labels.py, which reads FIELD_PROBLEMS sets).
FIELD_PROBLEMS = frozenset(
    {
        "required",
        "value_too_long",
        "email_not_valid",
        "phone_not_valid",
        "invalid_choice",
        "unknown_time_zone",
        "email_taken",
        "employee_id_taken",
        "email_required_for_sign_in",
        "site_not_found",
        "department_not_found",
        "user_not_found",
        "manager_loop",
    }
)

# The person types an event names (UserCreatedV3): never a vendor support account.
PersonTypeCode = Literal["technician", "requester", "service"]


@dataclass(frozen=True)
class Placement:
    """Where a person sits: records they request default to it (REQ-ADM-002)."""

    site_id: uuid.UUID | None
    department_id: uuid.UUID | None
    # Business rules may test it (WP-029, REQ-RUL-002: requester attributes).
    vip: bool = False
    # "The requester's manager" may run a transition (WP-029 part 2, REQ-WF-004).
    manager_id: uuid.UUID | None = None
    # technician / requester: whom a requester may raise a request for (WP-030, REQ-SR-011).
    user_type: str | None = None
    active: bool = True  # an active, not deleted person (lane B review, #182)
    can_sign_in: bool = True
    # Blocked in SupportX (D-209): still a person records may name and be raised for, but one who
    # may not act. Approvals waiting on them move to the administrators.
    sign_in_blocked: bool = False

    @property
    def vendor_support(self) -> bool:
        """A vendor support account (D-173): never a delegate, never the tenant's voice."""
        return self.user_type == SUPPORT_USER_TYPE


@dataclass(frozen=True)
class Reactivation:
    """What a deactivated person still holds, for the admin to confirm before reactivating."""

    role_ids: list[uuid.UUID]
    group_ids: list[uuid.UUID]


def _invalid(
    problems: Sequence[Problem],
) -> ValidationFailed:
    return ValidationFailed(
        errors=[
            FieldError(
                field=f"body.{name}",
                code=code,
                # A limit in the message when the check knows it (D-091; QA WP-021 BUG-02).
                message_key=f"errors.field.{code}_max"
                if code == "value_too_long" and "max_length" in params
                else f"errors.field.{code}",
                params=dict(params),
            )
            for name, code, params in problems
        ]
    )


def _clean(values: Mapping[str, Any]) -> dict[str, Any]:
    """Only person fields; text trimmed (empty → None)."""
    unknown = sorted(set(values) - PERSON_FIELDS)
    if unknown:
        raise _invalid([(name, "read_only", {}) for name in unknown])
    cleaned: dict[str, Any] = {}
    for name, value in values.items():
        if name in TEXT_FIELDS or name == "time_zone":
            cleaned[name] = clean_text(value)
        else:
            cleaned[name] = value
    return cleaned


async def _reference_problems(
    session: AsyncSession, user_id: uuid.UUID | None, values: Mapping[str, Any]
) -> list[Problem]:
    """Unknown or inactive site / department, unknown manager, a manager loop, taken values."""
    problems: list[Problem] = []
    site_id = values.get("site_id")
    if site_id is not None and not await active_unit_ids(session, "site", [site_id]):
        problems.append(("site_id", "site_not_found", {}))
    department_id = values.get("department_id")
    if department_id is not None and not await active_unit_ids(
        session, "department", [department_id]
    ):
        problems.append(("department_id", "department_not_found", {}))
    manager_id = values.get("manager_id")
    if manager_id is not None:
        if not await _live(session, manager_id):
            problems.append(("manager_id", "user_not_found", {}))
        elif user_id is not None and await _manages(session, user_id, manager_id):
            problems.append(("manager_id", "manager_loop", {}))
    email = values.get("email")
    if email and await _taken(session, func.lower(User.email) == email.lower(), user_id):
        problems.append(("email", "email_taken", {}))
    employee_id = values.get("employee_id")
    if employee_id and await _taken(session, User.employee_id == employee_id, user_id):
        problems.append(("employee_id", "employee_id_taken", {}))
    return problems


def _person_type(user_type: UserType) -> None:
    """People are technicians or requesters; a service identity is made by its connector."""
    if user_type not in PERSON_TYPES:
        raise _invalid([("user_type", "invalid_choice", {})])


async def _person(session: AsyncSession, user_id: uuid.UUID) -> User:
    """The person to change; a connector's service identity changes only with its connector."""
    current = await UserRepository(session).get(user_id)
    if current.user_type == UserType.SERVICE.value:
        raise Conflict(code="service_identity_managed")
    if current.user_type == SUPPORT_USER_TYPE:  # its grant alone manages it (lane B (1))
        raise Conflict(code="vendor_support_type_fixed")
    return current


async def get_person(session: AsyncSession, user_id: uuid.UUID) -> User:
    """A person (404 if none; 409 for a connector's service identity)."""
    return await _person(session, user_id)


async def set_directory_source(
    session: AsyncSession, user_id: uuid.UUID, directory: Literal["entra", "ldap"] | None
) -> User:
    """Mark who keeps the person (a directory, or SupportX when None), as a save.

    A save bumps the version and emits `UserUpdated`, so an open drawer locks or unlocks live
    (lane A's review of #168), and the history names the integration.
    """
    current = await _person(session, user_id)
    return await _save(
        session, current, current.version, {"directory_source": directory}, "integration"
    )


async def _live(session: AsyncSession, user_id: uuid.UUID) -> bool:
    found = await session.scalar(
        select(User.id).where(User.id == user_id, User.deleted_at.is_(None))
    )
    return found is not None


async def _taken(session: AsyncSession, condition: Any, user_id: uuid.UUID | None) -> bool:  # noqa: ANN401 - a SQL condition
    query = select(User.id).where(condition, User.deleted_at.is_(None))
    if user_id is not None:
        query = query.where(User.id != user_id)
    return await session.scalar(query.limit(1)) is not None


async def _manages(session: AsyncSession, user_id: uuid.UUID, manager_id: uuid.UUID) -> bool:
    """Whether `user_id` is `manager_id` or above them in the chain (REQ-ADM-035 AC1)."""
    chain = (
        select(User.id, User.manager_id).where(User.id == manager_id).cte("chain", recursive=True)
    )
    chain = chain.union(select(User.id, User.manager_id).join(chain, User.id == chain.c.manager_id))
    found = await session.scalar(select(chain.c.id).where(chain.c.id == user_id).limit(1))
    return found is not None


def _with_name(current: User | None, values: dict[str, Any]) -> dict[str, Any]:
    """Keep display_name in step with first/last name unless the admin set their own."""
    if "display_name" in values:
        custom = values["display_name"]
        values["name_custom"] = custom is not None
        if custom is not None:
            return values
    first = values.get("first_name", current.first_name if current else None)
    last = values.get("last_name", current.last_name if current else None)
    custom_now = current is not None and current.name_custom and "display_name" not in values
    if first and not custom_now:
        values["display_name"] = full_name(first, last)
    return values


async def create_person(  # noqa: PLR0913 - keyword-only person settings
    session: AsyncSession,
    values: Mapping[str, Any],
    *,
    user_type: UserType = UserType.REQUESTER,
    can_sign_in: bool = True,
    source: Literal["admin", "import", "email", "integration"] = "admin",
    now: datetime | None = None,
) -> User:
    """Add a person (REQ-ADM-002). Technicians take a seat; sign-in needs an email address."""
    _person_type(user_type)
    now = now or datetime.now(UTC)
    clean = _clean(values)
    clean.setdefault("first_name", None)
    problems: list[Problem] = list(person_problems(clean))
    if can_sign_in and not clean.get("email"):
        problems.append(("email", "email_required_for_sign_in", {}))
    problems += await _reference_problems(session, None, clean)
    if problems:
        raise _invalid(problems)
    if user_type is UserType.TECHNICIAN:
        await hold_limit(session, LimitKey.TECHNICIANS)
        await reserve_capacity(session, LimitKey.TECHNICIANS, code="technician_limit_reached")
    clean = _with_name(None, clean)
    person = User(
        **clean,
        user_type=user_type.value,
        can_sign_in=can_sign_in,
        invited_at=now if can_sign_in else None,
        roles_mapped_at=now,  # SupportX owns this person's roles; Keycloak's are not mapped
    )
    try:
        person = await UserRepository(session).add(person)
    except IntegrityError as exc:  # a parallel add took the email or employee ID
        raise Conflict(code="user_email_conflict") from exc
    await grant_system_role(session, person.id, user_type.value)
    await record_changes(
        session,
        record_type=USER_RECORD_TYPE,
        record_id=person.id,
        version=person.version,
        kind="created",
        changes=[],
        source=source if source in {"import", "email", "integration"} else "ui",
    )
    await record_event(
        session,
        # A person's type only (checked by _person_type above): never vendor_support here.
        UserCreatedV3(
            user_id=person.id, user_type=cast("PersonTypeCode", user_type.value), source=source
        ),
        aggregate_id=person.id,
        aggregate_version=person.version,
    )
    return person


async def changes_email(session: AsyncSession, user_id: uuid.UUID, email: object) -> bool:
    """Whether `email` would change the person's sign-in address (REQ-SEC-027).

    The route then asks for a recent confirmation: the address is where password resets go.
    Compared as it would be stored (trimmed), so a case-only change still asks.
    """
    current = await _person(session, user_id)
    return clean_text(email) != current.email


async def update_person(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    expected_version: int,
    changes: Mapping[str, Any],
    source: Source = "api",
) -> User:
    """Change the person record (REQ-ADM-002). A stale version gets an explained 409."""
    current = await _person(session, user_id)  # not a person (service, vendor support): 409 first
    clean = _clean(changes)
    if current.directory_source is not None and source != "integration":
        managed = sorted(
            name
            for name, value in clean.items()
            if name in DIRECTORY_FIELDS and getattr(current, name) != value
        )
        if managed:  # the directory owns these: the next sync would undo the change
            raise _invalid([(name, "managed_by_directory", {}) for name in managed])
    clean = _with_name(current, clean)
    problems: list[Problem] = list(person_problems(clean))
    if "email" in clean and clean["email"] is None and current.can_sign_in:
        problems.append(("email", "email_required_for_sign_in", {}))
    # Only references that change are checked: an inactive site stays on the people it had.
    moved = {
        name: value
        for name, value in clean.items()
        if (name in UUID_FIELDS or name in {"email", "employee_id"})
        and getattr(current, name) != value
    }
    problems += await _reference_problems(session, user_id, moved)
    if problems:
        raise _invalid(problems)
    return await _save(session, current, expected_version, clean, source)


async def save_marks(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    expected_version: int,
    values: Mapping[str, Any],
    source: Source = "ui",
) -> User:
    """Fields no person form edits (the legal hold, D-171 H1), saved as any person change.

    If-Match, field history and `user.updated` as `update_person`; the caller checks the values.
    """
    current = await _person(session, user_id)
    return await _save(session, current, expected_version, values, source)


async def _save(
    session: AsyncSession,
    current: User,
    expected_version: int,
    values: Mapping[str, Any],
    source: Source,
) -> User:
    changed = sorted(name for name, value in values.items() if getattr(current, name) != value)
    if not changed:
        if current.version != expected_version:
            raise await explain_user_conflict(
                session,
                Conflict(
                    code="version_conflict",
                    params={
                        "expected_version": expected_version,
                        "current_version": current.version,
                    },
                ),
                current.id,
            )
        return current
    before = {name: getattr(current, name) for name in changed}
    try:
        updated = await UserRepository(session).update(
            current.id, expected_version=expected_version, changes={n: values[n] for n in changed}
        )
    except Conflict as error:
        raise await explain_user_conflict(session, error, current.id) from error
    except IntegrityError as exc:
        raise Conflict(code="user_email_conflict") from exc
    await record_changes(
        session,
        record_type=USER_RECORD_TYPE,
        record_id=current.id,
        version=updated.version,
        kind="updated",
        changes=[Change(name, _logged(before[name]), _logged(values[name])) for name in changed],
        source=source,
    )
    await record_event(
        session,
        UserUpdated(
            user_id=current.id,
            changed_fields=changed,
            managers=[m for m in (before.get("manager_id"), values.get("manager_id")) if m]
            if "manager_id" in changed
            else [],
        ),
        aggregate_id=current.id,
        aggregate_version=updated.version,
    )
    return updated


def _logged(value: Any) -> Any:  # noqa: ANN401 - any person field value
    """The value as the field history stores it (JSON): IDs and times as text (QA BUG-08)."""
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value


async def set_user_type(
    session: AsyncSession, user_id: uuid.UUID, user_type: UserType, *, expected_version: int
) -> User:
    """Make a person a technician (takes a seat, gets the technician role) or a requester.

    A requester never holds the technician role. A tenant admin stays a technician: the admin
    role is removed first (so the tenant never loses its last admin this way).
    """
    _person_type(user_type)
    current = await _person(session, user_id)
    # A vendor support account's type is set when its grant makes it and never changes (lane B
    # (1), WP-057 S4c-1): the type is what every check of its access reads.
    if current.user_type == SUPPORT_USER_TYPE:
        raise Conflict(code="vendor_support_type_fixed")
    if current.user_type == user_type.value:
        return await _save(session, current, expected_version, {}, "ui")
    if user_type is UserType.TECHNICIAN:
        if current.status == "active":
            await hold_limit(session, LimitKey.TECHNICIANS)
            await reserve_capacity(session, LimitKey.TECHNICIANS, code="technician_limit_reached")
        await grant_system_role(session, user_id, UserType.TECHNICIAN.value)
        # The type's system role replaces the other one (QA WP-021 BUG-06).
        held = await _held(session, user_id)
        await revoke_roles(
            session, user_id, [role_id for key, role_id in held if key == UserType.REQUESTER.value]
        )
    else:
        if await holds_tenant_admin(session, user_id):
            raise Conflict(code="tenant_admin_is_technician")
        held = await _held(session, user_id)
        technician_roles = [role_id for key, role_id in held if key == "technician"]
        await revoke_roles(session, user_id, technician_roles)
        await grant_system_role(session, user_id, UserType.REQUESTER.value)
    return await _save(session, current, expected_version, {"user_type": user_type.value}, "ui")


async def set_sign_in(  # noqa: PLR0913 - the record, the version and the change, explicit
    session: AsyncSession,
    actor_id: uuid.UUID | None,
    user_id: uuid.UUID,
    allowed: bool,  # noqa: FBT001 - the one setting this changes
    *,
    expected_version: int,
    end_sessions: EndSessions | None = None,
) -> User:
    """Allow sign-in (needs an email address; marks the invitation) or stop it (ends sessions)."""
    current = await _person(session, user_id)
    if allowed == current.can_sign_in:
        return await _save(session, current, expected_version, {}, "ui")
    if allowed and current.erased_at is not None:
        raise Conflict(code="person_already_erased")
    if allowed and not current.email:
        raise _invalid([("email", "email_required_for_sign_in", {})])
    if not allowed and user_id == actor_id:
        raise PermissionDenied(code="cannot_stop_own_sign_in")
    values: dict[str, Any] = {"can_sign_in": allowed}
    if allowed:
        values["invited_at"] = datetime.now(UTC)
    updated = await _save(session, current, expected_version, values, "ui")
    if not allowed:
        await clear_links(session, user_id)  # a copied invite link stops working (REQ-SEC-021)
        _end_after_commit(session, user_id, end_sessions)
    return updated


async def deactivate(  # noqa: PLR0913 - the record, the version and who asks, explicit
    session: AsyncSession,
    actor_id: uuid.UUID | None,
    user_id: uuid.UUID,
    *,
    expected_version: int,
    end_sessions: EndSessions | None = None,
    directory: Literal["entra", "ldap"] | None = None,
) -> User:
    """Deactivate (REQ-ADM-005): cannot sign in, frees the seat, keeps every record and role.

    `directory`: the directory sync deactivates a leaver (REQ-INT-064); the event says so, for
    lane A's "needs reassignment" view, and the history names the integration.
    """
    current = await _person(session, user_id)
    history: Source = "ui" if directory is None else "integration"
    if current.status == "disabled":
        return await _save(session, current, expected_version, {}, history)
    if user_id == actor_id:
        raise PermissionDenied(code="cannot_deactivate_self")
    if await holds_tenant_admin(session, user_id):
        await guard_last_admin(session, user_id)  # the last active admin is never deactivated
    updated = await _save(session, current, expected_version, {"status": "disabled"}, history)
    # Compiled permissions go stale at the commit, in this process at once (as a block does) and in
    # the others when the status event reaches the invalidation consumer: a cached subject of
    # theirs (an admin's preview of them, D-209's #739 re-read) never outlives the change here.
    access_changed(session)
    await record_event(
        session,
        UserStatusChanged(
            user_id=user_id,
            status="disabled",
            reason="admin" if directory is None else "directory",
            source=directory,
        ),
        aggregate_id=user_id,
        aggregate_version=updated.version,
    )
    await clear_links(session, user_id)  # a copied invite link stops working (REQ-SEC-021)
    # Their e-mailed action links (approve or reject) stop working too, as on erasure: a decision
    # re-checks the person now, and this makes a forwarded or old link open nothing at all.
    await revoke_for_recipient(session, user_id)
    _end_after_commit(session, user_id, end_sessions)
    return updated


async def save_system(session: AsyncSession, current: User, values: Mapping[str, Any]) -> User:
    """A change the system makes to a person (no If-Match): versioned, history `system`, live."""
    return await _save(session, current, current.version, values, "system")


MAX_BLOCK_REASON = 500  # migration 0236's check


@dataclass(frozen=True)
class Blocked:
    """The blocked person, and what the block revoked with them (for the audit entry)."""

    person: User
    api_keys_revoked: int = 0
    action_links_revoked: int = 0


async def block_sign_in(  # noqa: PLR0913 - the record, the version, who asks and why, explicit
    session: AsyncSession,
    actor_id: uuid.UUID | None,
    facts: RequestFacts,
    user_id: uuid.UUID,
    *,
    reason: str,
    expected_version: int,
    end_sessions: EndSessions | None = None,
) -> "Blocked":
    """Disable in SupportX now (D-209): the person may not sign in or act here, from the commit.

    SupportX's own block, enforced at sign-in and in every subject (policy.compile), so it holds
    whatever the directory or Keycloak says, and a sync never lifts it. In the same transaction:
    their API keys are revoked, their emailed action links and invite links stop working, and
    the block event moves their pending approvals to the administrators. After the commit their
    SupportX sessions end and their realtime connections close; their Keycloak sessions and
    offline sessions are signed out by the sweep (`sign_in_block_sessions`), retried until done.
    Blocking again changes nothing.
    """
    current = await _person(session, user_id)
    if current.sign_in_blocked_at is not None:
        return Blocked(await _save(session, current, expected_version, {}, "ui"))
    if current.erased_at is not None:
        raise Conflict(code="person_already_erased")
    if user_id == actor_id:
        raise PermissionDenied(code="cannot_block_own_sign_in")
    clean = reason.strip()
    if not clean:
        raise _invalid([("reason", "required", {})])
    if len(clean) > MAX_BLOCK_REASON:
        raise _invalid([("reason", "too_long", {"max": MAX_BLOCK_REASON})])
    if await holds_tenant_admin(session, user_id):
        await guard_last_admin(session, user_id)  # never the last administrator
    now = datetime.now(UTC)
    updated = await _save(
        session,
        current,
        expected_version,
        {
            "sign_in_blocked_at": now,
            "sign_in_blocked_by": actor_id,
            "sign_in_block_reason_text": clean,
            # Only a person who has signed in has Keycloak sessions to end.
            "sign_in_block_sessions_pending": current.external_subject is not None,
            "sign_in_block_sessions_failed_at": None,
        },
        "ui",
    )
    # Compiled permissions of the tenant go stale at the commit in this process (as for a role
    # change), and in the others when the saved person's event reaches the consumer (lane C).
    access_changed(session)
    keys = await api_keys.revoke_owner_keys(session, actor_id, facts, user_id, now)
    links = await revoke_for_recipient(session, user_id)
    await clear_links(session, user_id)  # a copied invite link stops working (REQ-SEC-021)
    await record_event(
        session,
        UserSignInBlocked(user_id=user_id),
        aggregate_id=user_id,
        aggregate_version=updated.version,
    )
    _end_after_commit(session, user_id, end_sessions)
    return Blocked(updated, api_keys_revoked=keys, action_links_revoked=links)


async def allow_sign_in(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    expected_version: int,
) -> User:
    """Lift SupportX's block (D-209). AD's own state, revoked keys and used links stay as they are.

    Allowing again changes nothing for a person who is not blocked. Keycloak sign-outs still
    pending stop being retried: there is nothing left to end once the person may sign in.
    """
    current = await _person(session, user_id)
    if current.sign_in_blocked_at is None:
        return await _save(session, current, expected_version, {}, "ui")
    updated = await _save(
        session,
        current,
        expected_version,
        {
            "sign_in_blocked_at": None,
            "sign_in_blocked_by": None,
            "sign_in_block_reason_text": None,
            "sign_in_block_sessions_pending": False,
            "sign_in_block_sessions_failed_at": None,
        },
        "ui",
    )
    access_changed(session)
    await record_event(
        session,
        UserSignInUnblocked(user_id=user_id),
        aggregate_id=user_id,
        aggregate_version=updated.version,
    )
    return updated


async def reactivation(session: AsyncSession, user_id: uuid.UUID) -> Reactivation:
    """The roles and groups a person still holds, offered for confirmation on reactivation."""
    await _person(session, user_id)
    held = await _held(session, user_id)
    groups = await memberships(session, user_id)
    return Reactivation(
        role_ids=[role_id for _key, role_id in held], group_ids=sorted(groups.group_ids)
    )


async def erasure_in_progress(session: AsyncSession, user_id: uuid.UUID) -> bool:
    """An erasure of this person is approved, running or failed half-way (frozen, ADR-052)."""
    found = await session.scalar(
        select(PersonErasure.id)
        .where(
            PersonErasure.person_id == user_id,
            PersonErasure.state.in_([s.value for s in erasure_rules.FROZEN_STATES]),
        )
        .limit(1)
    )
    return found is not None


async def reactivate(  # noqa: PLR0913 - the record, the version and what is kept, explicit
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    expected_version: int,
    keep_role_ids: Sequence[uuid.UUID],
    keep_group_ids: Sequence[uuid.UUID],
    directory: Literal["entra", "ldap"] | None = None,
) -> User:
    """Reactivate, keeping only the confirmed roles and groups (REQ-ADM-005 AC3).

    `directory`: the directory enabled the person again (the sync keeps what they held).
    """
    current = await _person(session, user_id)
    if current.erased_at is not None:
        raise Conflict(code="person_already_erased")  # erasure is not undoable (ADR-052)
    if await erasure_in_progress(session, user_id):
        # Frozen at step 1, anonymised at step 5: in between they stay disabled (lane C, #507).
        raise Conflict(code=erasure_rules.IN_PROGRESS)
    history: Source = "ui" if directory is None else "integration"
    if current.status == "active":
        return await _save(session, current, expected_version, {}, history)
    if current.user_type == UserType.TECHNICIAN.value:
        await hold_limit(session, LimitKey.TECHNICIANS)
        await reserve_capacity(session, LimitKey.TECHNICIANS, code="technician_limit_reached")
    held = await _held(session, user_id)
    keep_roles = set(keep_role_ids)
    await revoke_roles(
        session, user_id, [role_id for _key, role_id in held if role_id not in keep_roles]
    )
    groups = await memberships(session, user_id)
    await leave_groups(session, user_id, sorted(groups.group_ids - set(keep_group_ids)))
    # A person always keeps the system role of their type.
    await grant_system_role(session, user_id, current.user_type)
    updated = await _save(session, current, expected_version, {"status": "active"}, history)
    await record_event(
        session,
        UserStatusChanged(
            user_id=user_id,
            status="active",
            reason="admin" if directory is None else "directory",
            source=directory,
        ),
        aggregate_id=user_id,
        aggregate_version=updated.version,
    )
    return updated


async def _held(session: AsyncSession, user_id: uuid.UUID) -> list[tuple[str | None, uuid.UUID]]:
    rows = await session.execute(
        select(Role.key, UserRole.role_id)
        .join(Role, Role.id == UserRole.role_id)
        .where(UserRole.user_id == user_id)
    )
    return [(row.key, row.role_id) for row in rows]


def _end_after_commit(
    session: AsyncSession, user_id: uuid.UUID, end_sessions: EndSessions | None
) -> None:
    """Sessions end once the change is committed. Backstop: sign-in refuses the person."""
    if end_sessions is None:
        return

    async def end() -> None:
        await end_sessions(user_id)

    after_commit(session, end)


NOBODY = Placement(None, None, active=False, can_sign_in=False)  # see person_placement


async def person_placement(session: AsyncSession, user_id: uuid.UUID | None) -> Placement:
    """The person's site and department (a record they request takes them as defaults).

    The department's site is used when the person has a department but no site of their own.
    No person, or an ID with no row this session can see (a random ID, or another tenant's user,
    which RLS hides), fails closed: not active and unable to sign in, so no caller can treat a
    stranger as a live person (lane B's and the coordinator's #582 follow-up).
    """
    if user_id is None:
        return NOBODY
    row = (
        await session.execute(
            select(
                User.site_id,
                User.department_id,
                User.vip,
                User.manager_id,
                User.user_type,
                User.status,
                User.deleted_at,
                User.can_sign_in,
                User.sign_in_blocked_at,
            ).where(User.id == user_id)
        )
    ).one_or_none()
    if row is None:
        return NOBODY
    site_id = row.site_id
    if site_id is None and row.department_id is not None:
        site_id = await department_site(session, row.department_id)
    return Placement(
        site_id,
        row.department_id,
        row.vip,
        row.manager_id,
        row.user_type,
        active=row.status == "active" and row.deleted_at is None,
        can_sign_in=bool(row.can_sign_in),
        sign_in_blocked=row.sign_in_blocked_at is not None,
    )


async def _people_using(column: Any, session: AsyncSession, unit_id: uuid.UUID) -> int:  # noqa: ANN401 - a User column
    count = await session.scalar(
        select(func.count()).select_from(User).where(column == unit_id, User.deleted_at.is_(None))
    )
    return int(count or 0)


async def _people_at_site(session: AsyncSession, unit_id: uuid.UUID) -> int:
    return await _people_using(User.site_id, session, unit_id)


async def _people_in_department(session: AsyncSession, unit_id: uuid.UUID) -> int:
    return await _people_using(User.department_id, session, unit_id)


def register_people_usage() -> None:
    """A site or department people sit at cannot be removed (organization asks here)."""
    register_usage("site", "people", _people_at_site)
    register_usage("department", "people", _people_in_department)


async def person_by_email(session: AsyncSession, email: str) -> uuid.UUID | None:
    """The tenant's active person with this address (WP-024 mail senders), or None."""
    found: uuid.UUID | None = await session.scalar(
        select(User.id).where(
            func.lower(User.email) == email.strip().lower(),
            User.status == "active",
            User.deleted_at.is_(None),
        )
    )
    return found


async def create_requester_from_mail(session: AsyncSession, *, email: str, name: str) -> uuid.UUID:
    """A requester made from the sender of a mail (REQ-INC-027 AC1), with no sign-in yet.

    They can be invited later like anyone; until then they reply by mail. Recorded with the
    source "email" in the person's history.
    """
    first, _, last = (name.strip() or email.split("@", 1)[0]).partition(" ")
    person = await create_person(
        session,
        {
            "email": email.strip().lower(),
            "first_name": first[:100],
            "last_name": last[:100] or None,
        },
        user_type=UserType.REQUESTER,
        can_sign_in=False,
        source="email",
    )
    return person.id
