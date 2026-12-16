"""User directory: list, read and the SupportX-owned preferences (WP-008).

Since WP-021 SupportX owns the whole person record (D-092): admins edit it in people.py, and a
sign-in only records the time. The user edits their own preferences here (reply signature, time
zone, layout, language), with optimistic concurrency, and
each change emits `identity_access.user.updated` in the same transaction (CLAUDE.md rules b, g).

Permissions (WP-016 policy layer; the route checks the permission, this layer the record):
- list and read other users: `users.view`, filtered to the subject's scope;
- read yourself: any signed-in user;
- change preferences: `profile.edit`, own record only.
Field visibility: `last_login_at` only for subjects holding `users.manage`.
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any
from zoneinfo import available_timezones

from sqlalchemy import ColumnElement, and_, false, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Conflict, FieldError, PermissionDenied, ValidationFailed
from app.modules.identity_access.domain.identity import (
    DATE_FORMATS,
    DIGITS,
    NOT_PEOPLE,
    PERSON_TYPES,
    TEXT_SCALES,
    TIME_FORMATS,
    URDU_SCRIPTS,
    WEEK_STARTS,
    FormDensity,
    NavLayout,
    ThemeMode,
    UserType,
)
from app.modules.identity_access.domain.people import clean_text, person_problems
from app.modules.identity_access.domain.policy import RecordFacts, Subject
from app.modules.identity_access.events import UserUpdated
from app.modules.identity_access.infra.models import ApiKey, Role, User
from app.modules.identity_access.service.identity_settings import get_identity_settings
from app.modules.identity_access.service.masking import contacts_masked, shown_name
from app.modules.identity_access.service.person_search import person_match
from app.modules.identity_access.service.policy import (
    FieldRule,
    ResourceType,
    authorize,
    authorize_stored,
    require,
    scope_filter,
)
from app.modules.organization import Audience, AudienceResolver, users_in_groups, users_in_sites
from app.shared.api.filters import FieldType, FilterField, ResourceFields
from app.shared.api.listing import ListQuery, PageResult, paginate
from app.shared.db.repository import Repository
from app.shared.events import record_event
from app.shared.history import (
    Change,
    Source,
    explain_conflict,
    record_changes,
    register_people_names,
)
from app.shared.mail import Language

USER_RECORD_TYPE = "user"

# The person's own contact details (REQ-PRT-013 AC2, WP-028): only when the tenant allows it
# (identity settings `people_edit_contact`) and no directory keeps them.
CONTACT_FIELDS = frozenset({"phone", "mobile"})
UI_LOCALES = frozenset({"en", "ar", "ur"})
EDITABLE_FIELDS = frozenset(
    {
        "signature",
        "time_zone",
        "nav_layout",
        "form_density",
        "ui_locale",
        "theme_mode",
        "text_scale",
        "week_start",
        "date_format",
        "time_format",
        "digits",
        "urdu_script",
        *CONTACT_FIELDS,
    }
)
# Preferences that may be cleared (null: back to the default) and the values each may take.
_CHOICES: dict[str, frozenset[object]] = {
    "ui_locale": frozenset(UI_LOCALES),
    "theme_mode": frozenset(mode.value for mode in ThemeMode),
    "text_scale": frozenset(TEXT_SCALES),
    "week_start": frozenset(WEEK_STARTS),
    "date_format": frozenset(DATE_FORMATS),
    "time_format": frozenset(TIME_FORMATS),
    "digits": frozenset(DIGITS),
    "urdu_script": frozenset(URDU_SCRIPTS),
}
MAX_SIGNATURE_LENGTH = 2000

USER_FIELDS = ResourceFields(
    name="users",
    fields={
        "id": FilterField(User.id, FieldType.UUID),
        "email": FilterField(User.email, FieldType.STRING, sortable=True),
        "display_name": FilterField(User.display_name, FieldType.STRING, sortable=True),
        "user_type": FilterField(
            User.user_type, FieldType.ENUM, values=frozenset(t.value for t in PERSON_TYPES)
        ),
        "status": FilterField(
            User.status, FieldType.ENUM, values=frozenset({"active", "disabled"})
        ),
        "locale": FilterField(User.locale, FieldType.ENUM, values=frozenset({"en", "ar", "ur"})),
        "created_at": FilterField(User.created_at, FieldType.DATETIME, sortable=True, simple=False),
        "updated_at": FilterField(User.updated_at, FieldType.DATETIME, simple=False),
        "last_login_at": FilterField(
            User.last_login_at, FieldType.DATETIME, sortable=True, simple=False
        ),
        # The person record (WP-021): the people views filter on these.
        "employee_id": FilterField(User.employee_id, FieldType.STRING),
        "job_title": FilterField(User.job_title, FieldType.STRING),
        "site_id": FilterField(User.site_id, FieldType.UUID),
        "department_id": FilterField(User.department_id, FieldType.UUID),
        "manager_id": FilterField(User.manager_id, FieldType.UUID),
        "vip": FilterField(User.vip, FieldType.BOOLEAN),
        "can_sign_in": FilterField(User.can_sign_in, FieldType.BOOLEAN),
    },
    id_column=User.id,
    default_sort=("display_name",),
)


class UserRepository(Repository[User]):
    """Users of the session's tenant."""

    model = User


def users_resource() -> ResourceType:
    """How the policy applies to user records (WP-016).

    own = the user themselves; site/group = users sharing one of the subject's sites/groups;
    the last sign-in time is only shown to subjects who manage users.
    """
    return ResourceType(
        name="users",
        fields=USER_FIELDS,
        owner_columns=(User.id,),
        site_scope=lambda ids: User.id.in_(users_in_sites(ids)),
        group_scope=lambda ids: User.id.in_(users_in_groups(ids)),
        field_rules={
            "last_login_at": FieldRule("users.manage"),
            "description": FieldRule("users.manage"),
            "invited_at": FieldRule("users.manage"),
            # D-209: who blocked them and why is for the people who may block or lift it.
            "sign_in_blocked_by": FieldRule("users.manage"),
            "sign_in_block_reason_text": FieldRule("users.manage"),
            "sign_in_block_sessions_pending": FieldRule("users.manage"),
        },
    )


USERS = users_resource()


async def list_users(
    session: AsyncSession, subject: Subject, query: ListQuery, *, text: str | None = None
) -> PageResult[User]:
    """One page of the users the subject may see (users.view, scope-filtered).

    `text` searches names and emails (word forms, Arabic and Urdu spellings, typos; WP-027); the
    page keeps the requested sort, so paging stays stable.
    """
    visible_rows = select(User).where(
        User.deleted_at.is_(None),
        User.user_type.not_in(NOT_PEOPLE),  # service and vendor support accounts: not people
        scope_filter(subject, "users.view", USERS),
    )
    if text:
        found = await person_match(session, text)  # names only for support (D-180)
        # Typed, but nothing searchable (only punctuation): nobody matches.
        visible_rows = visible_rows.where(found.predicate if found is not None else false())
    return await paginate(session, visible_rows, query)


async def people_matching(
    session: AsyncSession, text: str, *, viewer: Subject, limit: int = 200
) -> list[uuid.UUID]:
    """IDs of the tenant's people whose name or email matches `text`, best first.

    For other modules' searches by person ("incidents requested by Ahmed"): they filter their own
    records by these IDs and their own scope, so this reveals nothing on its own. A support
    session matches names only, and is refused (403 person_search_masked) when names are masked
    (D-180, person_search).

    `viewer` (required, so no caller can forget it; lane B's #1002 review): without the
    directory (users.view, a requester) names only, never an address, so a picker or a search
    can't answer "does x@corp exist?" (D-237). Staff keep e-mail search.
    """
    names_only = not viewer.holds("users.view")
    found = await person_match(session, text, names_only=names_only)
    if found is None:
        return []
    rows = await session.scalars(
        select(User.id)
        .where(User.deleted_at.is_(None), User.user_type.not_in(NOT_PEOPLE), found.predicate)
        .order_by(found.rank.desc(), User.id)
        .limit(limit)
    )
    return list(rows)


async def direct_reports(session: AsyncSession, manager_id: uuid.UUID) -> list[uuid.UUID]:
    """IDs of the live people whose manager is `manager_id` (the "from my direct reports" view).

    Like `people_matching`, other modules filter their own records by these IDs and their own
    scope, so this reveals nothing on its own.
    """
    rows = await session.scalars(
        select(User.id).where(User.deleted_at.is_(None), User.manager_id == manager_id)
    )
    return list(rows)


async def get_user(session: AsyncSession, subject: Subject, user_id: uuid.UUID) -> User:
    """Yourself always; anyone else with users.view in scope (404 if absent)."""
    user = await UserRepository(session).get(user_id)
    if user_id != subject.user_id:
        require(
            await authorize_stored(session, subject, "users.view", USERS, User.id, user_id),
            "users.view",
        )
    return user


def _contact_values(changes: Mapping[str, Any]) -> tuple[dict[str, Any], list[FieldError]]:
    """Phone and mobile, trimmed, with the people rules (length, characters)."""
    given = {name: clean_text(changes[name]) for name in CONTACT_FIELDS if name in changes}
    errors = [
        FieldError(
            field=f"body.{field}",
            code=code,
            message_key=f"errors.field.{code}",
            params=dict(params),
        )
        for field, code, params in person_problems(given)
    ]
    found: dict[str, Any] = {} if errors else dict(given)
    return found, errors


def _validate(changes: Mapping[str, Any]) -> dict[str, Any]:
    clean, errors = _contact_values(changes)
    others = {name: value for name, value in changes.items() if name not in CONTACT_FIELDS}
    for name, value in others.items():
        if name not in EDITABLE_FIELDS:
            errors.append(
                FieldError(
                    field=f"body.{name}", code="read_only", message_key="errors.field.read_only"
                )
            )
        elif name == "time_zone" and value is not None and value not in available_timezones():
            errors.append(
                FieldError(
                    field="body.time_zone",
                    code="invalid_choice",
                    message_key="errors.field.invalid_choice",
                )
            )
        elif name in _CHOICES and value is not None and value not in _CHOICES[name]:
            errors.append(
                FieldError(
                    field=f"body.{name}",
                    code="invalid_choice",
                    message_key="errors.field.invalid_choice",
                )
            )
        elif (
            name == "nav_layout"
            and value is not None
            and value not in {layout.value for layout in NavLayout}
        ):
            errors.append(
                FieldError(
                    field="body.nav_layout",
                    code="invalid_choice",
                    message_key="errors.field.invalid_choice",
                )
            )
        elif (
            name == "form_density"
            and value is not None
            and value not in {d.value for d in FormDensity}
        ):
            errors.append(
                FieldError(
                    field="body.form_density",
                    code="invalid_choice",
                    message_key="errors.field.invalid_choice",
                )
            )
        elif name == "signature" and value is not None and len(value) > MAX_SIGNATURE_LENGTH:
            errors.append(
                FieldError(
                    field="body.signature",
                    code="value_too_long",
                    message_key="errors.field.value_too_long",
                    params={"max_length": MAX_SIGNATURE_LENGTH},
                )
            )
        else:
            clean[name] = value
    if errors:
        raise ValidationFailed(errors=errors)
    return clean


async def contact_editable(session: AsyncSession, user: User) -> bool:
    """Whether the person may change their own phone and mobile (My account shows the fields)."""
    return (
        user.directory_source is None and (await get_identity_settings(session)).people_edit_contact
    )


async def _check_contact(session: AsyncSession, current: User, contact: Sequence[str]) -> None:
    """Own contact details change only when the tenant allows it and no directory keeps them."""
    if not contact:
        return
    if not (await get_identity_settings(session)).people_edit_contact:
        raise PermissionDenied(code="contact_editing_off")
    if current.directory_source is not None:  # the next sync would undo it (#168's lock)
        raise ValidationFailed(
            errors=[
                FieldError(
                    field=f"body.{name}",
                    code="managed_by_directory",
                    message_key="errors.field.managed_by_directory",
                    params={"source": current.directory_source},
                )
                for name in contact
            ]
        )


async def update_preferences(  # noqa: PLR0913 - the record, the version and the change, explicit
    session: AsyncSession,
    subject: Subject,
    user_id: uuid.UUID,
    *,
    expected_version: int,
    changes: Mapping[str, Any],
    source: Source = "api",
) -> User:
    """Change your own preferences if the record is still at `expected_version`.

    Each save is kept in the field history; a stale version gets a 409 saying who changed which
    fields since (WP-012 follow-up).
    """
    if user_id != subject.user_id:
        raise PermissionDenied(code="own_profile_only")
    require(
        authorize(subject, "profile.edit", USERS, RecordFacts(owner_ids=frozenset({user_id}))),
        "profile.edit",
    )
    clean = _validate(changes)
    current = await UserRepository(session).get(user_id)
    changed = sorted(name for name, value in clean.items() if getattr(current, name) != value)
    await _check_contact(session, current, [n for n in changed if n in CONTACT_FIELDS])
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
                user_id,
            )
        return current  # nothing to change: no new version, no event
    before = {name: getattr(current, name) for name in changed}
    try:
        updated = await UserRepository(session).update(
            user_id, expected_version=expected_version, changes={n: clean[n] for n in changed}
        )
    except Conflict as error:
        raise await explain_user_conflict(session, error, user_id) from error
    await record_changes(
        session,
        record_type=USER_RECORD_TYPE,
        record_id=user_id,
        version=updated.version,
        kind="updated",
        changes=[Change(name, before[name], clean[name]) for name in changed],
        source=source,
    )
    await record_event(
        session,
        UserUpdated(user_id=user_id, changed_fields=changed),
        aggregate_id=user_id,
        aggregate_version=updated.version,
    )
    return updated


async def explain_user_conflict(
    session: AsyncSession, error: Conflict, user_id: uuid.UUID
) -> Conflict:
    """The 409 for a stale person record: who changed which fields since (WP-012)."""
    return await explain_conflict(
        session,
        error,
        record_type=USER_RECORD_TYPE,
        record_id=user_id,
        names=lambda ids: display_names(session, ids),
    )


async def user_names(session: AsyncSession, user_ids: Sequence[str]) -> dict[str, str]:
    """{user id: display name} for users of the session's tenant (unknown IDs left out).

    For other modules' messages and history ("changed by Aisha Tech"): names only, nothing else.
    """
    wanted: list[uuid.UUID] = []
    for raw in user_ids:
        try:
            wanted.append(uuid.UUID(str(raw)))
        except ValueError:
            continue
    if not wanted:
        return {}
    rows = await session.execute(select(User.id, User.display_name).where(User.id.in_(wanted)))
    # The UI labels an empty name (D-173, D-180); an address used as a name is withheld too.
    return {str(row.id): shown_name(session, row.display_name) for row in rows}


async def api_key_names(session: AsyncSession, key_ids: Sequence[str]) -> dict[str, str]:
    """{key id: key name} for the session's tenant (WP-057 S4b: the audit names a key actor).

    Names only, never the key's text or scopes; a deleted key keeps its name in the log.
    """
    wanted: list[uuid.UUID] = []
    for raw in key_ids:
        try:
            wanted.append(uuid.UUID(str(raw)))
        except ValueError:
            continue
    if not wanted:
        return {}
    rows = await session.execute(select(ApiKey.id, ApiKey.name).where(ApiKey.id.in_(wanted)))
    return {str(row.id): row.name for row in rows}


async def user_contacts(
    session: AsyncSession, user_ids: Sequence[str]
) -> dict[str, tuple[str, str]]:
    """{user id: (display name, email)} for users of the session's tenant.

    Pickers and record pages tell two people with the same name apart by their email (Area 15
    lesson). Unknown IDs are left out.
    """
    wanted: list[uuid.UUID] = []
    for raw in user_ids:
        try:
            wanted.append(uuid.UUID(str(raw)))
        except ValueError:
            continue
    if not wanted:
        return {}
    rows = await session.execute(
        select(User.id, User.display_name, User.email).where(User.id.in_(wanted))
    )
    # Removed, never hashed or partial (lane B (c)): e-mail always for support, names on request.
    hide_contacts = contacts_masked(session)
    return {
        str(row.id): (shown_name(session, row.display_name), "" if hide_contacts else row.email)
        for row in rows
    }


async def display_names(session: AsyncSession, user_ids: Sequence[str]) -> list[str]:
    """Display names in the given order (unknown IDs skipped)."""
    names = await user_names(session, user_ids)
    return [names[str(user_id)] for user_id in user_ids if str(user_id) in names]


# Every module's 409 names who saved the record since (QA WP-029 BUG-05).
register_people_names(display_names)


@dataclass(frozen=True)
class MailRecipient:
    """Who gets a system e-mail and in which language (WP-035 scheduled reports)."""

    name: str
    email: str
    language: Language


def _mail_language(code: str | None) -> Language:
    # Imports and Keycloak can bring regional codes ("ar-SA"): the language part decides.
    base = (code or "en").split("-")[0].lower()
    return "ar" if base == "ar" else "ur" if base == "ur" else "en"


async def mail_recipients(
    session: AsyncSession, user_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, MailRecipient]:
    """Active users of the session's tenant with an e-mail address, in one query.

    The language is the user's interface language, else their locale, else English. Inactive,
    deleted, unknown and address-less users are left out, so nobody gets mail they should not.
    """
    if not user_ids:
        return {}
    rows = await session.execute(
        select(User.id, User.display_name, User.email, User.ui_locale, User.locale).where(
            User.id.in_(list(user_ids)),
            User.status == "active",
            User.deleted_at.is_(None),
            # Connectors' identities and vendor support accounts are never sent anything (a
            # worker builds mail unmasked: WP-057 S4c-2, lane B; REQ-INT-012).
            User.user_type.not_in(NOT_PEOPLE),
        )
    )
    found: dict[uuid.UUID, MailRecipient] = {}
    for row in rows:
        if not row.email:
            continue
        found[row.id] = MailRecipient(
            name=row.display_name,
            email=row.email,
            language=_mail_language(row.ui_locale or row.locale),
        )
    return found


@dataclass(frozen=True)
class NotifiablePerson:
    """Who gets a notification, in which language and zone (WP-023, REQ-INC-133)."""

    name: str
    email: str | None  # in-app notifications need no address
    language: Language | None  # None: they chose none; the site's default applies
    time_zone: str | None  # None: the site's or the tenant's zone


async def notifiable_people(
    session: AsyncSession, user_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, NotifiablePerson]:
    """Active users of the session's tenant, in one query; inactive and unknown are left out."""
    if not user_ids:
        return {}
    rows = await session.execute(
        select(
            User.id, User.display_name, User.email, User.ui_locale, User.locale, User.time_zone
        ).where(
            User.id.in_(list(user_ids)),
            User.status == "active",
            User.deleted_at.is_(None),
            # Never a recipient: a notice is rendered unmasked by a worker (S4c-2, lane B (a)).
            User.user_type.not_in(NOT_PEOPLE),
        )
    )
    return {
        row.id: NotifiablePerson(
            name=row.display_name,
            email=row.email or None,
            language=_mail_language(code) if (code := row.ui_locale or row.locale) else None,
            time_zone=row.time_zone,
        )
        for row in rows
    }


async def people_by_site(session: AsyncSession) -> dict[uuid.UUID, int]:
    """How many people have each site as their own (organization's Sites list, PEO-01).

    Deactivated people count too: they still name the site, which matters before removing it.
    Removed users and service identities never count.
    """
    rows = await session.execute(
        select(User.site_id, func.count())
        .where(
            User.deleted_at.is_(None),
            User.user_type.not_in(NOT_PEOPLE),
            User.site_id.is_not(None),
        )
        .group_by(User.site_id)
    )
    return {site_id: int(count) for site_id, count in rows.all() if site_id is not None}


def _in_audience(audience: Audience) -> ColumnElement[bool]:
    """Active people at the audience's sites or departments, or in its groups (each once)."""
    reach: list[ColumnElement[bool]] = []
    if audience.site_ids:
        reach.append(User.site_id.in_(list(audience.site_ids)))
    if audience.department_ids:
        reach.append(User.department_id.in_(list(audience.department_ids)))
    if audience.group_ids:
        reach.append(User.id.in_(users_in_groups(audience.group_ids)))
    return and_(
        User.deleted_at.is_(None),
        User.status == "active",
        User.user_type.not_in(NOT_PEOPLE),
        or_(*reach) if reach else false(),
    )


async def audience_count(session: AsyncSession, audience: Audience) -> int:
    """How many active people an audience reaches, each once (organization's resolver, 0185)."""
    return int(await session.scalar(select(func.count(User.id)).where(_in_audience(audience))) or 0)


async def audience_people(
    session: AsyncSession, audience: Audience, limit: int
) -> list[tuple[uuid.UUID, str]]:
    """Up to `limit` of them, by name, in name order.

    The caller checked `users.view`, which a vendor support account never holds (D-173).
    """
    rows = await session.execute(
        select(User.id, User.display_name)
        .where(_in_audience(audience))
        .order_by(User.display_name, User.id)
        .limit(limit)
    )
    return [(row.id, row.display_name) for row in rows]


AUDIENCE_RESOLVER = AudienceResolver(count=audience_count, people=audience_people)


async def active_user_ids(
    session: AsyncSession, user_ids: Sequence[uuid.UUID]
) -> frozenset[uuid.UUID]:
    """Which of `user_ids` are active people of the session's tenant (no service identities).

    For other modules that name someone to a duty (a release role, REQ-REL-024): a deactivated
    or removed user, or a connector's identity, is never named.
    """
    if not user_ids:
        return frozenset()
    rows = await session.scalars(
        select(User.id).where(
            User.id.in_(list(user_ids)),
            User.deleted_at.is_(None),  # a removed user may still say "active" (lane B)
            User.status == "active",
            User.user_type.not_in(NOT_PEOPLE),
        )
    )
    return frozenset(rows)


async def active_staff_user_ids(
    session: AsyncSession, user_ids: Sequence[uuid.UUID]
) -> frozenset[uuid.UUID]:
    """Which of `user_ids` are active console people of the session's tenant (DSH-027).

    As `active_user_ids`, and technicians only: a requester-only account never opens the
    console, so a dashboard is never shared with one.
    """
    if not user_ids:
        return frozenset()
    rows = await session.scalars(
        select(User.id).where(
            User.id.in_(list(user_ids)),
            User.deleted_at.is_(None),
            User.status == "active",
            User.user_type == UserType.TECHNICIAN.value,
        )
    )
    return frozenset(rows)


async def existing_role_ids(
    session: AsyncSession, role_ids: Sequence[uuid.UUID]
) -> frozenset[uuid.UUID]:
    """Which of `role_ids` are live roles of the session's tenant, system or custom (DSH-027)."""
    if not role_ids:
        return frozenset()
    rows = await session.scalars(
        select(Role.id).where(Role.id.in_(list(role_ids)), Role.deleted_at.is_(None))
    )
    return frozenset(rows)


async def service_account_ids(
    session: AsyncSession, user_ids: Sequence[uuid.UUID]
) -> frozenset[uuid.UUID]:
    """Which of `user_ids` are service accounts of the session's tenant, active or not.

    For "did a person do this?" (lane A's external-problem touch rule, WP-053 S7a): an actor that
    is a user but not in this set is a person, even one deactivated or removed since. A vendor's
    support engineer (D-173) is a person, so never in it. Other tenants' IDs are absent (RLS).
    """
    if not user_ids:
        return frozenset()
    rows = await session.scalars(
        select(User.id).where(User.id.in_(list(user_ids)), User.user_type == UserType.SERVICE.value)
    )
    return frozenset(rows)
