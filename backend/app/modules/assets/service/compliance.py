"""Licence compliance, computed live (WP-065 L5; REQ-SAM-014, REQ-SAM-015).

Nothing is stored: every answer is computed from the installations, allocations, licences and
rights as they stand, so it is as live as they are (AC2: each of them publishes on the
software channel, and these queries sit under the software root, which that refetches).

**One query per screen, never one per title** (the coordinator, 12-21): the overview is a
single aggregate statement whatever the number of titles, with a timed test at ~1,000 titles
and 10,000 installations.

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
    and_,
    case,
    cast,
    false,
    func,
    literal,
    or_,
    select,
    true,
)
from sqlalchemy.ext.asyncio import AsyncSession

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


def _live_installations(site_id: uuid.UUID | None) -> Any:  # noqa: ANN401 - a select
    query = (
        select(SoftwareInstallation.title_id, func.count().label("installed"))
        .where(
            SoftwareInstallation.uninstalled_at.is_(None),
            SoftwareInstallation.deleted_at.is_(None),
        )
        .group_by(SoftwareInstallation.title_id)
    )
    if site_id is not None:
        query = query.join(Asset, Asset.id == SoftwareInstallation.asset_id).where(
            Asset.site_id == site_id
        )
    return query.cte("installed")


def _own_uses(on: date, site_id: uuid.UUID | None) -> Any:  # noqa: ANN401 - a select
    uses = _uses(on)
    query = (
        select(
            SoftwareLicence.title_id,
            func.sum(case((uses == UNLIMITED, 0), else_=uses)).label("uses"),
            func.bool_or(uses == UNLIMITED).label("unlimited"),
        )
        .join(SoftwareLicenceType, SoftwareLicenceType.id == SoftwareLicence.licence_type_id)
        .where(SoftwareLicence.deleted_at.is_(None))
        .group_by(SoftwareLicence.title_id)
    )
    if site_id is not None:  # AC3: the site's own licences and the organisation's
        query = query.where(
            or_(SoftwareLicence.org_wide.is_(true()), SoftwareLicence.site_id == site_id)
        )
    return query.cte("own_uses")


def _in_force(on: date) -> ColumnElement[bool]:
    """A licence whose seats count today: not trashed, not expired, and not an upgrade."""
    return and_(
        SoftwareLicence.deleted_at.is_(None),
        SoftwareLicence.kind != "upgrade",
        or_(SoftwareLicence.expires_on.is_(None), SoftwareLicence.expires_on >= on),
    )


def _downgrade_seats(on: date, site_id: uuid.UUID | None) -> tuple[Any, Any]:
    """Seats given away through rights (per giving title) and received (per receiving title).

    Only licences in force cross seats (an expired or upgrade licence has no uses of its own to
    give, so counting its seats would push `allowed` below 0: lane B's #1049 review). Per site
    (AC3), a crossing counts when the installation is on that site and the giving licence is in
    the site's pool (its own or the organisation's), the same pool `_own_uses` counts.
    """
    query = (
        select(
            SoftwareLicence.title_id.label("giver"),
            SoftwareInstallation.title_id.label("receiver"),
        )
        .select_from(SoftwareAllocation)
        .join(SoftwareLicence, SoftwareLicence.id == SoftwareAllocation.licence_id)
        .join(SoftwareInstallation, SoftwareInstallation.id == SoftwareAllocation.installation_id)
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
    crossing = query.cte("crossing")
    given = (
        select(crossing.c.giver.label("title_id"), func.count().label("seats"))
        .group_by(crossing.c.giver)
        .cte("given")
    )
    received = (
        select(crossing.c.receiver.label("title_id"), func.count().label("seats"))
        .group_by(crossing.c.receiver)
        .cte("received")
    )
    return given, received


def _rows(  # noqa: PLR0913 - the screen's filters
    *,
    site_id: uuid.UUID | None,
    status: Status | None,
    after: str | None,
    title_id: uuid.UUID | None,
    limit: int,
    on: date,
) -> Any:  # noqa: ANN401 - a select
    installed = _live_installations(site_id)
    own = _own_uses(on, site_id)
    given, received = _downgrade_seats(on, site_id)
    count = func.coalesce(installed.c.installed, 0)
    unlimited = func.coalesce(own.c.unlimited, false())
    # Clamped in SQL, so the status filters agree with the standing shown (never below 0).
    allowed = func.greatest(
        func.coalesce(own.c.uses, 0)
        - func.coalesce(given.c.seats, 0)
        + func.coalesce(received.c.seats, 0),
        0,
    )
    query = (
        select(
            SoftwareTitle.id,
            SoftwareTitle.name,
            SoftwareTitle.version_label,
            cast(count, Integer).label("installed"),
            cast(allowed, Integer).label("allowed"),
            unlimited.label("unlimited"),
        )
        .outerjoin(installed, installed.c.title_id == SoftwareTitle.id)
        .outerjoin(own, own.c.title_id == SoftwareTitle.id)
        .outerjoin(given, given.c.title_id == SoftwareTitle.id)
        .outerjoin(received, received.c.title_id == SoftwareTitle.id)
        .where(
            SoftwareTitle.deleted_at.is_(None),
            # managed: something installed or licensed (a bare catalogue entry has no standing)
            or_(installed.c.installed.is_not(None), own.c.title_id.is_not(None)),
        )
    )
    if title_id is not None:
        query = query.where(SoftwareTitle.id == title_id)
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
                SoftwareTitle.name > name,
                and_(SoftwareTitle.name == name, SoftwareTitle.id > uuid.UUID(last)),
            )
        )
    return query.order_by(SoftwareTitle.name, SoftwareTitle.id).limit(limit)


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
