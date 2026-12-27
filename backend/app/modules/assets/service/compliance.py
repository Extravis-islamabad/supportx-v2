"""Licence compliance, computed live (WP-065 L5; REQ-SAM-014, REQ-SAM-015).

Nothing is stored: every answer is computed from the installations, allocations, licences and
rights as they stand, so it is as live as they are (AC2: each of them publishes on the
software channel, and these queries sit under the software root, which that refetches).

**One query per screen, never one per title** (the coordinator, 12-21): the overview is a
single aggregate statement whatever the number of titles, with a timed test at ~1,000 titles
and 10,000 installations.

**No join for the planner to get wrong**: each table contributes rows per title to one
UNION ALL, grouped once by title. An earlier shape joined whole-tenant aggregates to the
titles; right after a bulk import (before autovacuum's ANALYZE) PostgreSQL took each aggregate
for 1 row and re-ran it per title, which is quadratic (503 request_too_slow in CI at 1,000
titles). A grouped union is one pass over each table, with or without statistics.

For each title:
- installed: its live installations (imported or by hand; L4's unallocated ones count);
- allowed: the uses of its own licences in force (an upgrade 0; unlimited makes it unlimited),
  minus the seats those licences gave other titles through downgrade rights, plus the seats
  other titles' licences gave it (REQ-SAM-014: a downgrade use takes one seat of the giving
  licence's own cap);
- per site (AC3): that site's installations against its own site licences plus the
  organisation-wide ones.
"""

import uuid
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import (
    ColumnElement,
    Integer,
    String,
    and_,
    case,
    cast,
    false,
    func,
    literal,
    null,
    or_,
    select,
    true,
    union_all,
)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import QueryableAttribute

from app.modules.assets.domain.compliance import Standing, Status, standing
from app.modules.assets.infra.models import (
    Asset,
    SoftwareAllocation,
    SoftwareInstallation,
    SoftwareLicence,
    SoftwareLicenceType,
    SoftwareTitle,
)
from app.modules.assets.service.assets import _require
from app.modules.assets.service.software import VIEW
from app.modules.identity_access import Subject
from app.shared.clock import system_clock

PAGE = 50
UNLIMITED = -1  # SQL's marker for "no cap" inside a sum (any licence → the title is unlimited)


@dataclass(frozen=True, slots=True)
class TitleCompliance:
    """One title's standing, named for the overview."""

    title_id: uuid.UUID
    name: str
    standing: Standing


@dataclass(frozen=True, slots=True)
class CompliancePage:
    """A page of the overview, alphabetical; `after` continues it."""

    items: list[TitleCompliance]
    after: str | None


def _uses(on: date) -> ColumnElement[Any]:
    """One licence's uses in SQL, as `allowed_uses` (UNLIMITED marks no cap; 0 if not in force)."""
    in_force = or_(SoftwareLicence.expires_on.is_(None), SoftwareLicence.expires_on >= on)
    counted = SoftwareLicenceType.allowance.in_(("volume", "per_user", "concurrent"))
    return case(
        (~in_force, literal(0)),
        (SoftwareLicence.kind == "upgrade", literal(0)),
        (SoftwareLicenceType.allowance == "unlimited", literal(UNLIMITED)),
        (counted, func.coalesce(SoftwareLicence.quantity, 0)),
        else_=literal(1),
    )


def _row(  # noqa: PLR0913 - one column per contribution
    title: QueryableAttribute[uuid.UUID],
    *,
    is_title: bool = False,
    installed: int = 0,
    licences: int = 0,
    uses: ColumnElement[Any] | None = None,
    unlimited: ColumnElement[bool] | None = None,
    given: int = 0,
    received: int = 0,
) -> list[ColumnElement[Any]]:
    """One branch's columns of the union, in its fixed order (nulls typed for PostgreSQL)."""
    return [
        title.label("title_id"),
        (SoftwareTitle.name if is_title else cast(null(), String)).label("name"),
        (SoftwareTitle.version_label if is_title else cast(null(), String)).label("version_label"),
        (true() if is_title else false()).label("is_title"),
        literal(installed).label("installed"),
        literal(licences).label("licences"),
        (literal(0) if uses is None else uses).label("uses"),
        (false() if unlimited is None else unlimited).label("unlimited"),
        literal(given).label("given"),
        literal(received).label("received"),
    ]


def _installations(site_id: uuid.UUID | None) -> Any:  # noqa: ANN401 - a select
    query = select(*_row(SoftwareInstallation.title_id, installed=1)).where(
        SoftwareInstallation.uninstalled_at.is_(None),
        SoftwareInstallation.deleted_at.is_(None),
    )
    if site_id is not None:
        query = query.join(Asset, Asset.id == SoftwareInstallation.asset_id).where(
            Asset.site_id == site_id
        )
    return query


def _licences(on: date, site_id: uuid.UUID | None) -> Any:  # noqa: ANN401 - a select
    uses = _uses(on)
    query = (
        select(
            *_row(
                SoftwareLicence.title_id,
                licences=1,
                uses=case((uses == UNLIMITED, 0), else_=uses),
                unlimited=uses == UNLIMITED,
            )
        )
        .join(SoftwareLicenceType, SoftwareLicenceType.id == SoftwareLicence.licence_type_id)
        .where(SoftwareLicence.deleted_at.is_(None))
    )
    if site_id is not None:  # AC3: the site's own licences and the organisation's
        query = query.where(
            or_(SoftwareLicence.org_wide.is_(true()), SoftwareLicence.site_id == site_id)
        )
    return query


def _in_force(on: date) -> ColumnElement[bool]:
    """A licence whose seats count today: not trashed, not expired, and not an upgrade."""
    return and_(
        SoftwareLicence.deleted_at.is_(None),
        SoftwareLicence.kind != "upgrade",
        or_(SoftwareLicence.expires_on.is_(None), SoftwareLicence.expires_on >= on),
    )


def _downgrade_seats(on: date, site_id: uuid.UUID | None) -> tuple[Any, Any]:
    """One row per seat given away through rights (to the giver) and received (to the receiver).

    Only licences in force cross seats (an expired or upgrade licence has no uses of its own to
    give, so counting its seats would push `allowed` below 0: lane B's #1049 review). Per site
    (AC3), a crossing counts when the installation is on that site and the giving licence is in
    the site's pool (its own or the organisation's), the same pool `_licences` counts.
    """

    def crossing(title: QueryableAttribute[uuid.UUID], *, given: int = 0, received: int = 0) -> Any:  # noqa: ANN401 - a select
        query = (
            select(*_row(title, given=given, received=received))
            .select_from(SoftwareAllocation)
            .join(SoftwareLicence, SoftwareLicence.id == SoftwareAllocation.licence_id)
            .join(
                SoftwareInstallation,
                SoftwareInstallation.id == SoftwareAllocation.installation_id,
            )
            .where(
                SoftwareAllocation.released_at.is_(None),
                SoftwareAllocation.deleted_at.is_(None),
                SoftwareInstallation.uninstalled_at.is_(None),
                SoftwareInstallation.deleted_at.is_(None),
                SoftwareInstallation.title_id != SoftwareLicence.title_id,
                _in_force(on),
            )
        )
        if site_id is not None:
            query = query.join(Asset, Asset.id == SoftwareInstallation.asset_id).where(
                Asset.site_id == site_id,
                or_(SoftwareLicence.org_wide.is_(true()), SoftwareLicence.site_id == site_id),
            )
        return query

    return (
        crossing(SoftwareLicence.title_id, given=1),
        crossing(SoftwareInstallation.title_id, received=1),
    )


def _rows(  # noqa: PLR0913 - the screen's filters
    *,
    site_id: uuid.UUID | None,
    status: Status | None,
    after: str | None,
    title_id: uuid.UUID | None,
    limit: int,
    on: date,
) -> Any:  # noqa: ANN401 - a select
    given, received = _downgrade_seats(on, site_id)
    branches = [
        select(*_row(SoftwareTitle.id, is_title=True)).where(SoftwareTitle.deleted_at.is_(None)),
        _installations(site_id),
        _licences(on, site_id),
        given,
        received,
    ]
    if title_id is not None:  # one title: each branch reads only its rows (its title index)
        branches = [b.where(b.selected_columns.title_id == title_id) for b in branches]
    part = union_all(*branches).subquery("part")
    grouped = (
        select(
            part.c.title_id,
            func.max(part.c.name).label("name"),
            func.max(part.c.version_label).label("version_label"),
            func.sum(part.c.installed).label("installed"),
            func.sum(part.c.licences).label("licences"),
            func.sum(part.c.uses).label("uses"),
            func.bool_or(part.c.unlimited).label("unlimited"),
            func.sum(part.c.given).label("given"),
            func.sum(part.c.received).label("received"),
        )
        .group_by(part.c.title_id)
        # a live title (a trashed one has no row of its own, so its installations drop out)
        .having(func.bool_or(part.c.is_title))
        .subquery("standing")
    )
    count = grouped.c.installed
    unlimited = grouped.c.unlimited
    # Clamped in SQL, so the status filters agree with the standing shown (never below 0).
    allowed = func.greatest(grouped.c.uses - grouped.c.given + grouped.c.received, 0)
    query = select(
        grouped.c.title_id.label("id"),
        grouped.c.name,
        grouped.c.version_label,
        cast(count, Integer).label("installed"),
        cast(allowed, Integer).label("allowed"),
        unlimited.label("unlimited"),
    ).where(
        # managed: something installed or licensed (a bare catalogue entry has no standing)
        or_(count > 0, grouped.c.licences > 0),
    )
    if status is Status.COMPLIANT:
        query = query.where(or_(unlimited.is_(true()), count == allowed))
    elif status is Status.UNDER:
        query = query.where(unlimited.is_(false()), count > allowed)
    elif status is Status.OVER:
        query = query.where(unlimited.is_(false()), count < allowed)
    if after is not None:
        name, _, last = after.rpartition("|")
        query = query.where(
            or_(
                grouped.c.name > name,
                and_(grouped.c.name == name, grouped.c.title_id > uuid.UUID(last)),
            )
        )
    return query.order_by(grouped.c.name, grouped.c.title_id).limit(limit)


def _of(row: Any) -> TitleCompliance:  # noqa: ANN401 - a result row
    allowed = None if row.unlimited else max(int(row.allowed), 0)
    name = " ".join(p for p in (row.name, row.version_label) if p)
    return TitleCompliance(row.id, name, standing(int(row.installed), allowed))


async def overview(
    session: AsyncSession,
    subject: Subject,
    *,
    site_id: uuid.UUID | None = None,
    status: Status | None = None,
    after: str | None = None,
) -> CompliancePage:
    """Every managed title's standing, alphabetical, a page at a time: ONE query (AC2's speed)."""
    _require(subject, VIEW)
    found = list(
        await session.execute(
            _rows(
                site_id=site_id, status=status, after=after, title_id=None, limit=PAGE + 1,
                on=system_clock.now().date(),
            )
        )
    )  # fmt: skip
    items = [_of(r) for r in found[:PAGE]]
    more = len(found) > PAGE
    last = found[PAGE - 1] if more else None
    return CompliancePage(items, None if last is None else f"{last.name}|{last.id}")


async def title_compliance(
    session: AsyncSession, subject: Subject, title_id: uuid.UUID, site_id: uuid.UUID | None = None
) -> Standing:
    """One title's standing (for the whole organisation, or one site)."""
    _require(subject, VIEW)
    found = list(
        await session.execute(
            _rows(
                site_id=site_id, status=None, after=None, title_id=title_id, limit=1,
                on=system_clock.now().date(),
            )
        )
    )  # fmt: skip
    return _of(found[0]).standing if found else standing(0, 0)


__all__ = ["PAGE", "CompliancePage", "TitleCompliance", "overview", "title_compliance"]
