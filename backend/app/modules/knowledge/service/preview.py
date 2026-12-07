"""Preview as a reader (REQ-KB-047, WP-060 S6, trimmed): pick an audience and view.

Who may preview: holders of `knowledge.edit_any`, `knowledge.approve` or
`knowledge.manage_settings` at any scope; an article's own author or owner for that article.
No new permission. The previewer must see the article as staff first (404 otherwise, as every
knowledge read), then a missing right is a 403.

The audience is a requester (scope `own`) placed at the chosen site, group and department. It is
turned into a `Reader` and runs `articles.reader_rule`, the rule a real requester's request runs,
so a preview can't drift from what a requester sees. Nothing is signed in as anyone: no session,
no token (AC3). Every call is audited by the route (`knowledge.preview`).
"""

import uuid
from dataclasses import dataclass
from datetime import date

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import FieldError, PermissionDenied, ValidationFailed
from app.modules.identity_access import Subject
from app.modules.knowledge.service import articles, portal
from app.modules.knowledge.service.access import (
    APPROVE,
    EDIT_ANY,
    MANAGE_SETTINGS,
    is_staff,
    staff_sees,
)
from app.modules.organization import existing_departments, existing_unit_ids
from app.shared.clock import system_clock

PREVIEWERS = (EDIT_ANY, APPROVE, MANAGE_SETTINGS)
REQUESTER_SCOPE = "own"


@dataclass(frozen=True)
class Audience:
    """The chosen audience: a requester at this site, group and department (each optional)."""

    site_id: uuid.UUID | None = None
    group_id: uuid.UUID | None = None
    department_id: uuid.UUID | None = None


def may_preview(subject: Subject) -> bool:
    """Holds one of the previewers' rights, at any scope."""
    return any(subject.holds(permission) for permission in PREVIEWERS)


def _refuse() -> PermissionDenied:
    return PermissionDenied(params={"permission": EDIT_ANY})


def reader_for(audience: Audience, today: date) -> articles.Reader:
    """The `Reader` of a requester placed in `audience` (scope `own`)."""
    return articles.Reader(
        scope=REQUESTER_SCOPE,
        group_ids=frozenset({audience.group_id}) if audience.group_id else frozenset(),
        site_ids=frozenset({audience.site_id}) if audience.site_id else frozenset(),
        department_id=audience.department_id,
        today=today,
    )


async def _checked(session: AsyncSession, audience: Audience) -> articles.Reader:
    """422 naming each site, group or department that is not a live one of this tenant.

    Checked through organization's public lookups (rule 5e); RLS hides other tenants' units.
    """
    problems: list[FieldError] = []
    if audience.site_id is not None and audience.site_id not in await existing_unit_ids(
        session, "site", [audience.site_id]
    ):
        problems.append(
            FieldError(
                field="query.as_site",
                code="site_not_found",
                message_key="errors.field.site_not_found",
            )
        )
    if audience.group_id is not None and audience.group_id not in await existing_unit_ids(
        session, "group", [audience.group_id]
    ):
        problems.append(
            FieldError(
                field="query.as_group",
                code="group_not_found",
                message_key="errors.field.group_not_found",
            )
        )
    if audience.department_id is not None and audience.department_id not in (
        await existing_departments(session, [audience.department_id])
    ):
        problems.append(
            FieldError(
                field="query.as_department",
                code="department_not_found",
                message_key="errors.field.department_not_found",
            )
        )
    if problems:
        raise ValidationFailed(errors=problems)
    return reader_for(audience, system_clock.now().date())


async def article(
    session: AsyncSession, subject: Subject, article_id: uuid.UUID, audience: Audience
) -> articles.ArticleView:
    """The article as the audience reads it; 404 `kb_article_not_found` when it can't."""
    if not is_staff(subject):
        raise _refuse()
    found = await articles.load_article(session, subject, article_id)  # 404 unless staff sees it
    if not may_preview(subject) and subject.user_id not in (found.owner_id, found.created_by):
        raise _refuse()
    reader = await _checked(session, audience)
    await portal.open_to(session, reader)  # requesters off: the requester's own 404
    return await articles.read_as(session, reader, article_id)


async def home(
    session: AsyncSession, subject: Subject, audience: Audience, *, language: str
) -> portal.PortalHome:
    """The portal's knowledge lists as the audience gets them."""
    if not (is_staff(subject) and may_preview(subject)):
        raise _refuse()
    # What the audience would see AND what the previewer may see as staff (lane C's #687 review):
    # the home preview never names an article the previewer could not open themselves. The
    # article preview gets the same from `load_article`; the requester rule is not forked.
    return await portal.home(
        session,
        await _checked(session, audience),
        language=language,
        within=staff_sees(subject),
    )
