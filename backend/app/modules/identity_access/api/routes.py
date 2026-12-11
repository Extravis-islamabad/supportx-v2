"""User directory endpoints: the reference list/detail/update endpoints for WP-008.

Every convention in docs/architecture/api-conventions.md is applied here: filter DSL, simple
query parameters, sorting, signed cursors, ETag / If-None-Match / If-Match, rate limiting.
"""

import uuid
from collections.abc import Mapping
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.authorization import require_permission, require_signed_in
from app.core.database import TenantSession
from app.core.errors import ProblemDetail
from app.modules.audit import AuditNote, audited, record_access
from app.modules.identity_access.domain.identity import (
    DateFormat,
    Digits,
    FormDensity,
    NavLayout,
    ThemeMode,
    TimeFormat,
    UrduScript,
    UserType,
    WeekStart,
)
from app.modules.identity_access.domain.policy import Subject
from app.modules.identity_access.infra.models import User
from app.modules.identity_access.service import directory
from app.modules.identity_access.service.policy import visible
from app.shared.api.concurrency import ExpectedVersion, not_modified, set_etag
from app.shared.api.listing import ListQuery, Page, list_query
from app.shared.api.ratelimit import rate_limit
from app.shared.history import source_of
from app.shared.labels import strip_isolates

router = APIRouter(
    prefix="/users",
    tags=["users"],
    dependencies=[Depends(rate_limit("users"))],
    responses={
        401: {"model": ProblemDetail, "description": "Not signed in."},
        403: {"model": ProblemDetail, "description": "Not allowed."},
        422: {"model": ProblemDetail, "description": "Invalid filter, sort, page size or body."},
        429: {"model": ProblemDetail, "description": "Rate limit exceeded."},
    },
)

UsersQuery = Annotated[
    ListQuery, Depends(list_query(directory.USER_FIELDS, extra_parameters=frozenset({"q"})))
]


class UserDetail(BaseModel):
    """A user of the tenant. Codes (`user_type`, `status`, `locale`) render through labels."""

    id: uuid.UUID
    email: str | None = Field(description="Null for a contact without an address (WP-021).")
    display_name: str
    first_name: str
    last_name: str | None
    name_custom: bool = Field(description="The display name was set by hand, not 'first last'.")
    employee_id: str | None
    job_title: str | None
    description: str | None = Field(default=None, description="Only for `users.manage`.")
    phone: str | None
    mobile: str | None
    vip: bool
    site_id: uuid.UUID | None
    department_id: uuid.UUID | None
    manager_id: uuid.UUID | None
    can_sign_in: bool = Field(description="False: a contact, who cannot sign in.")
    directory_source: Literal["entra", "ldap"] | None = Field(
        default=None,
        description="The directory that keeps this person (its fields are read-only here).",
    )
    invited_at: datetime | None = Field(default=None, description="Only for `users.manage`.")
    signed_in_before: bool = Field(
        default=False, description="Linked to a sign-in account (has signed in at least once)."
    )
    request_visibility: Literal["site"] | None
    user_type: UserType
    status: Literal["active", "disabled"]
    # D-209 "Disable in SupportX now": set while SupportX blocks the person, whatever the
    # directory says. The person's screens show that they are blocked; who did it, why and the
    # Keycloak sign-outs still running are for `users.manage` only.
    sign_in_blocked_at: datetime | None = Field(
        default=None, description="Blocked from signing in, in SupportX (D-209); null: not."
    )
    sign_in_blocked_by: uuid.UUID | None = Field(
        default=None, description="Only for `users.manage`."
    )
    sign_in_block_reason_text: str | None = Field(
        default=None, description="Only for `users.manage`."
    )
    sign_in_block_sessions_pending: bool | None = Field(
        default=None,
        description="Only for `users.manage` (null otherwise): their Keycloak sessions are "
        "still being ended.",
    )
    locale: Literal["en", "ar", "ur"]
    time_zone: str | None
    signature: str | None
    # Not chosen (NULL): read as the default (the validator below), so both stay required and
    # non-null in the contract (0071).
    nav_layout: NavLayout
    form_density: FormDensity
    ui_locale: Literal["en", "ar", "ur"] | None = Field(
        default=None, description="Language picked in the app; null: Keycloak's `locale`."
    )
    theme_mode: ThemeMode | None = Field(default=None, description="Null: the browser's.")
    text_scale: int | None = Field(default=None, description="Percent; null: 100.")
    week_start: WeekStart | None = Field(default=None, description="Null: the tenant's.")
    date_format: DateFormat | None = Field(default=None, description="Null: the tenant's.")
    time_format: TimeFormat | None = Field(default=None, description="Null: the tenant's.")
    digits: Digits | None = Field(default=None, description="Null: Western digits (D-135).")
    urdu_script: UrduScript | None = Field(default=None, description="Null: Naskh (D-137).")
    last_login_at: datetime | None
    created_at: datetime
    updated_at: datetime
    version: int = Field(description="Send it back as If-Match (the ETag) to update.")
    contact_editable: bool = Field(
        default=False,
        description="Your own record only: whether you may change phone and mobile here.",
    )
    withheld: list[str] = Field(
        default_factory=list,
        description=(
            "Fields you may not see on this person (shown as restricted, never as empty): a "
            "hidden value is null, which must not read as 'never' (QA 2026-12-09, P1-20)."
        ),
    )

    @field_validator("nav_layout", "form_density", mode="before")
    @classmethod
    def _default_when_not_chosen(cls, value: object, info: ValidationInfo) -> object:
        if value is not None:
            return value
        return NavLayout.SIDE if info.field_name == "nav_layout" else FormDensity.COMFORTABLE

    @classmethod
    def of(cls, user: User, subject: Subject) -> "UserDetail":
        """From the ORM row, with the fields the subject may not see hidden (WP-016)."""
        data = cls.model_validate(user, from_attributes=True).model_dump()
        data["signed_in_before"] = user.external_subject is not None
        data["withheld"] = withheld_fields(subject, data)
        return cls.model_validate(visible(subject, directory.USERS, data))


def withheld_fields(subject: Subject, data: Mapping[str, object]) -> list[str]:
    """The person's fields this viewer may not see, whatever their value (P1-20)."""
    return sorted(
        name
        for name, rule in directory.USERS.field_rules.items()
        if name in data and not subject.holds(rule.permission)
    )


async def _own_detail(session: AsyncSession, user: User, subject: Subject) -> UserDetail:
    """The detail, saying on your own record whether My account may change your numbers."""
    detail = UserDetail.of(user, subject)
    if user.id == subject.user_id:
        detail.contact_editable = await directory.contact_editable(session, user)
    return detail


class UserPage(Page[UserDetail]):
    """One page of users."""


class UserPreferencesPatch(BaseModel):
    """Fields SupportX owns. Identity fields come from Keycloak and cannot be set here."""

    model_config = ConfigDict(extra="forbid")

    signature: str | None = Field(default=None, max_length=2000, description="Reply signature.")
    time_zone: str | None = Field(default=None, max_length=64, description="IANA, e.g. Asia/Dubai.")
    nav_layout: NavLayout | None = Field(
        default=None, description="Navigation: top bar, side bar or compact side bar."
    )
    form_density: FormDensity | None = Field(
        default=None, description="Record forms: comfortable (one column) or compact (two)."
    )
    ui_locale: str | None = Field(
        default=None,
        max_length=8,
        description="UI language (en, ar, ur); null: follow the identity provider's locale.",
    )
    # WP-042 (REQ-ADM-059, 062). Null clears the choice: the default applies again.
    theme_mode: str | None = Field(
        default=None, max_length=16, description="light, dark, high_contrast or system."
    )
    text_scale: int | None = Field(default=None, description="Text size: 90 to 150, in tens.")
    week_start: str | None = Field(default=None, max_length=10, description="First weekday.")
    date_format: str | None = Field(default=None, max_length=12, description="e.g. dd/mm/yyyy.")
    time_format: str | None = Field(default=None, max_length=4, description="24h or 12h.")
    digits: str | None = Field(
        default=None, max_length=16, description="western or arabic_indic (D-135)."
    )
    urdu_script: str | None = Field(
        default=None, max_length=16, description="naskh or nastaliq (D-137)."
    )
    # REQ-PRT-013 AC2 (WP-028): only when the tenant allows it and no directory keeps them.
    phone: str | None = Field(default=None, max_length=100, description="Your phone number.")
    mobile: str | None = Field(default=None, max_length=100, description="Your mobile number.")


ViewUsers = Annotated[Subject, Depends(require_permission("users.view"))]
SignedIn = Annotated[Subject, Depends(require_signed_in())]
EditProfile = Annotated[Subject, Depends(require_permission("profile.edit"))]


@router.get("", summary="List users")
async def list_users(
    session: TenantSession,
    query: UsersQuery,
    subject: ViewUsers,
    q: Annotated[
        str | None,
        Query(
            max_length=200,
            description="Search names and emails: word starts, Arabic and Urdu spellings, typos.",
        ),
    ] = None,
) -> UserPage:
    """Users the caller may see (`users.view`, filtered to its scope).

    Filter with the DSL (`filter=`) and/or simple parameters (`status=active`), search with `q`,
    sort with `sort=-last_login_at,display_name`, page with `limit` and `cursor`.
    """
    page = await directory.list_users(
        session, subject, query, text=strip_isolates(q or "").strip() or None
    )
    return UserPage(
        items=[UserDetail.of(u, subject) for u in page.rows],
        next_cursor=page.next_cursor,
        has_more=page.has_more,
        estimated_total=page.estimated_total,
    )


# The person's own fields that are personal data (REQ-AUD-017): codes only are logged.
PERSONAL_FIELDS = ("email", "phone", "mobile", "employee_id", "job_title", "manager_id")


@router.get(
    "/{user_id}",
    summary="Get a user",
    responses={304: {"description": "Not modified (If-None-Match)."}},
)
async def get_user(
    user_id: uuid.UUID,
    request: Request,
    response: Response,
    session: TenantSession,
    subject: SignedIn,
) -> UserDetail:
    """One user, with its ETag. Yourself always; others with `users.view` in scope."""
    user = await directory.get_user(session, subject, user_id)
    if user.id != subject.user_id:
        # REQ-AUD-017 AC1: viewing someone's profile with personal data in it is one access entry
        # (when the tenant's log is on; once per 15 minutes per viewer).
        await record_access(
            session,
            kind="view",
            purpose="person_profile",
            subject_person_id=user.id,
            fields=[f for f in PERSONAL_FIELDS if getattr(user, f, None)],
        )
    cached = not_modified(request, user.version)
    if cached is not None:
        return cached  # type: ignore[return-value]  # 304 without a body
    set_etag(response, user.version)
    return await _own_detail(session, user, subject)


@router.patch(
    "/{user_id}",
    summary="Update your preferences",
    responses={
        409: {"model": ProblemDetail, "description": "Stale If-Match (says who changed what)."},
        428: {"model": ProblemDetail, "description": "If-Match missing."},
    },
)
async def update_user(  # noqa: PLR0913, PLR0917 - FastAPI dependencies
    user_id: uuid.UUID,
    body: UserPreferencesPatch,
    version: ExpectedVersion,
    response: Response,
    session: TenantSession,
    subject: EditProfile,
    request: Request,
    note: Annotated[
        AuditNote, audited("user.contact_changed", object_type="user", object_param="user_id")
    ],
) -> UserDetail:
    """Change your own preferences (and contact details if allowed). Needs `If-Match`.

    A stale If-Match gets 409 with `changed_fields`, `changed_by` and `changed_at`.
    """
    sent_contact = body.model_fields_set & directory.CONTACT_FIELDS
    before: dict[str, str | None] = {}
    if sent_contact and user_id == subject.user_id:  # others are refused by the service
        current = await directory.get_user(session, subject, user_id)
        before = {name: getattr(current, name) for name in sent_contact}
    user = await directory.update_preferences(
        session,
        subject,
        user_id,
        expected_version=version,
        changes=body.model_dump(include=body.model_fields_set),
        source=source_of(request),
    )
    # Contact details are personal data: audited when they really changed (field names only,
    # never the numbers); resending the same number writes no entry.
    contact = sorted(
        name
        for name in body.model_fields_set & directory.CONTACT_FIELDS
        if before.get(name) != getattr(user, name)
    )
    note.skip = not contact
    note.details = {"changed_fields": contact}
    set_etag(response, user.version)
    return await _own_detail(session, user, subject)
